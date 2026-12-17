"""FreeRouter's research services: search as a budgeted backend, the reader as a fetch fallback, typed errors and cooling."""
from __future__ import annotations

import pytest

from prophet_agent.research import fetch, freerouter, search

KEY = "sk-fr-test-not-a-real-key"


@pytest.fixture()
def fr(monkeypatch, tmp_path):
    """FreeRouter switched on with a fake transport; calls are recorded and answered from ``answers`` (path -> callable)."""
    monkeypatch.setenv("PROPHET_FREEROUTER_TOOLS", "1")
    monkeypatch.setenv("FREEROUTE_API_KEY", KEY)
    monkeypatch.setattr(freerouter, "budget_path", lambda: tmp_path / "budget.json")
    freerouter.reset()
    calls: list[tuple[str, dict]] = []
    answers: dict = {}

    def post(path, body, timeout):
        calls.append((path, body))
        answer = answers[path]
        return answer(body) if callable(answer) else answer
    monkeypatch.setattr(freerouter, "_post", post)
    yield calls, answers
    freerouter.reset()


def _rate_limited(body):
    raise freerouter.FreeRouterError("HTTP 429 rate_limit_exceeded: busy", code="rate_limit_exceeded", status=429,
                                     retry_after=12)


def test_search_falls_through_models_that_are_rate_limited_and_rests_them(fr):
    calls, answers = fr

    def by_model(body):
        if body["model"] == "exa/search":
            return _rate_limited(body)
        return {"model": body["model"], "data": [{"title": "RBA holds", "url": "https://www.rba.gov.au/x",
                                                  "highlights": ["The cash rate", "held at 4.85%"],
                                                  "published_date": "2026-12-02T00:00:00Z"},
                                                 {"title": "bad", "url": "ftp://nope"}]}
    answers["/search"] = by_model
    got = freerouter.search("RBA cash rate", num_results=3, start_date="2026-11-01")
    assert got["model"] == "tavily/search"
    assert got["results"] == [{"title": "RBA holds", "url": "https://www.rba.gov.au/x", "snippet": "The cash rate held at 4.85%",
                               "date": "2026-12-02"}]
    assert calls[0][1]["start_published_date"] == "2026-11-01"
    assert freerouter.cooling_left("exa/search") > 0, "a rate-limited model rests for its Retry-After"
    calls.clear()
    freerouter.search("RBA cash rate again")
    assert [b["model"] for _, b in calls] == ["tavily/search"], "a resting model is not asked"


def test_the_daily_budget_stops_calls_before_they_are_sent(fr, monkeypatch):
    calls, answers = fr
    monkeypatch.setenv("PROPHET_FR_SEARCH_PER_DAY", "2")
    monkeypatch.setenv("PROPHET_FR_SEARCH_RESERVE", "0")
    answers["/search"] = {"data": []}
    freerouter.search("one")
    freerouter.search("two")
    with pytest.raises(freerouter.FreeRouterError) as err:
        freerouter.search("three")
    assert err.value.code == "budget_spent" and len(calls) == 2
    assert freerouter.usage()["search"] == {"used": 2, "budget": 2, "reserve": 0}


def test_nothing_is_called_without_a_key_and_errors_never_carry_it(fr, monkeypatch):
    calls, answers = fr
    monkeypatch.setenv("FREEROUTE_API_KEY", "")
    monkeypatch.setattr(freerouter, "load_dotenv_values", lambda: {})
    assert not freerouter.configured()
    with pytest.raises(freerouter.FreeRouterError) as err:
        freerouter.extract("https://example.com/")
    assert err.value.code == "not_configured" and calls == []
    monkeypatch.setenv("FREEROUTE_API_KEY", KEY)

    def boom(body):
        raise freerouter.FreeRouterError("HTTP 503 provider_unavailable: down", code="provider_unavailable", status=503)
    answers["/extract"] = boom
    with pytest.raises(freerouter.FreeRouterError) as err:
        freerouter.extract("https://example.com/")
    assert KEY not in str(err.value)


def test_a_short_read_is_a_wall_not_a_page(fr):
    _, answers = fr
    answers["/extract"] = {"final_url": "https://x.example/", "title": "Sign in", "content": "Please sign in."}
    with pytest.raises(freerouter.FreeRouterError) as err:
        freerouter.extract("https://x.example/")
    assert err.value.code == "too_short"


def test_rerank_orders_by_relevance(fr):
    calls, answers = fr
    answers["/rerank"] = {"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.2}]}
    assert freerouter.rerank("vix", ["gold", "| August 2027 | 22.15 |"]) == [(1, 0.9), (0, 0.2)]
    assert calls[0][1]["truncate"] == "END"


def test_search_asks_freerouter_last_by_default_and_first_when_preferred(fr, monkeypatch):
    monkeypatch.delenv("PROPHET_SEARCH_BACKENDS", raising=False)
    monkeypatch.delenv("PROPHET_FR_SEARCH", raising=False)
    assert search.configured_backends()[-1] == "freerouter"
    assert search.configured_backends(prefer_freerouter=True)[0] == "freerouter"
    monkeypatch.setenv("PROPHET_FR_SEARCH", "off")
    assert "freerouter" not in search.configured_backends()
    monkeypatch.setenv("PROPHET_FREEROUTER_TOOLS", "0")
    monkeypatch.setenv("PROPHET_FR_SEARCH", "first")
    assert "freerouter" not in search.configured_backends(prefer_freerouter=True), "no key or switched off: never asked"


def test_web_search_reads_freerouter_rows_with_their_dates(fr, monkeypatch):
    _, answers = fr
    answers["/search"] = {"data": [{"title": "Gold at record", "url": "https://www.kitco.com/news/a?utm_source=x",
                                    "highlights": ["Gold rose"], "published_date": "2026-12-10"}]}
    found = search.web_search("gold price", backends=("freerouter",), use_cache=False, backoff_s=0)
    assert found.backend == "freerouter"
    assert [(h.url, h.date, h.snippet) for h in found] == [("https://www.kitco.com/news/a", "2026-12-10", "Gold rose")]


def test_a_blocked_fetch_is_read_through_the_reader_and_labelled(fr, monkeypatch, tmp_path):
    _, answers = fr
    monkeypatch.setattr(fetch, "_fetch_direct", lambda url, **kw: fetch._failed(url, "HTTP 403", status=403))
    body = "NAB Monthly Business Survey November 2026. Business conditions fell 4 points to -11. " * 5
    answers["/extract"] = {"final_url": "https://www.nab.com.au/survey", "title": "NAB survey", "content": body,
                           "published_time": "2026-12-08T00:30:00Z"}
    page = fetch.fetch_page("https://www.nab.com.au/survey", cache_dir=tmp_path)
    assert page.ok and page.text.startswith("NAB Monthly") and page.date == "2026-12-08"
    assert "FreeRouter's page reader" in page.note and "HTTP 403" in page.note
    again = fetch.fetch_page("https://www.nab.com.au/survey", cache_dir=tmp_path)
    assert again.cached, "a read is cached like a fetched page"


def test_failures_the_reader_must_not_retry_stand(fr, monkeypatch, tmp_path):
    calls, answers = fr
    answers["/extract"] = {"content": "x" * 500}
    for note in ("HTTP 404", "refused: the address is private", "robots.txt disallows this path", "fetch failed: ReadTimeout"):
        monkeypatch.setattr(fetch, "_fetch_direct", lambda url, note=note, **kw: fetch._failed(url, note))
        assert not fetch.fetch_page("https://example.org/p", cache_dir=tmp_path).ok
    assert calls == []
    assert fetch.reader_worthy("PDF files are not read; look for the HTML version or a text source")
    assert fetch.reader_worthy("interstitial login_wall (Sign in), not read: x (remembered from a fetch 1.0 hours ago; ...)")


def test_without_freerouter_a_blocked_fetch_stays_failed(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "_fetch_direct", lambda url, **kw: fetch._failed(url, "HTTP 403", status=403))
    page = fetch.fetch_page("https://www.nab.com.au/survey", cache_dir=tmp_path)
    assert not page.ok and page.note == "HTTP 403"


def test_only_code_can_ask_web_research_for_freerouter_first(monkeypatch):
    from prophet_agent.tools import research_tools
    seen = []
    monkeypatch.setattr(research_tools, "web_search",
                        lambda q, **kw: (seen.append(kw.get("prefer_freerouter")), search.SearchResult([]))[1])
    monkeypatch.setattr(research_tools, "_sleep", lambda s: None)
    research_tools.web_research_tool({"queries": ["gold price today"], "_premium_search": True}, "k1")
    research_tools.web_research_tool({"queries": ["gold price today"]}, "k2")
    assert seen and seen[0] is True and seen[-1] is False


def test_background_calls_leave_the_reserve_for_interactive_questions(fr, monkeypatch):
    calls, answers = fr
    monkeypatch.setenv("PROPHET_FR_SEARCH_PER_DAY", "3")
    monkeypatch.setenv("PROPHET_FR_SEARCH_RESERVE", "2")
    answers["/search"] = {"data": []}
    freerouter.search("mission fallback")
    with pytest.raises(freerouter.FreeRouterError) as err:
        freerouter.search("second mission fallback")
    assert err.value.code == "budget_spent" and "interactive" in str(err.value)
    with freerouter.interactive_scope():
        freerouter.search("a person asks")
    freerouter.search("a person asks again", interactive=True)
    assert len(calls) == 3
    monkeypatch.setenv("PROPHET_SEARCH_BACKENDS", "")
    monkeypatch.setenv("PROPHET_FR_SEARCH_PER_DAY", "4")
    found = search.web_search("asked through search", backends=("freerouter",), use_cache=False, backoff_s=0,
                              prefer_freerouter=True)
    assert found.answered == ["freerouter"] and len(calls) == 4


def test_a_reranker_reorders_the_word_matches_of_a_long_page_and_a_failing_one_changes_nothing():
    from prophet_agent.research.passages import select_passages
    filler = [f"Section {i}. The cash rate decision and the cash rate path are discussed in general terms in part {i}, "
              f"chapter {i + 1}. " * 6 for i in range(12)]
    answer = ("Members agreed to leave the target unchanged at 4.85 per cent. The rate stays where it was. "
              "Inflation remains above the band. " * 3)
    page = "\n\n".join(filler[:9] + [answer] + filler[9:])
    plain = select_passages(page, ["cash rate decision"], k=2)
    asked = []

    def rerank(query, docs):
        asked.append(len(docs))
        best = next(i for i, d in enumerate(docs) if "4.85" in d)
        return [(best, 0.99)] + [(i, 0.1) for i in range(len(docs)) if i != best]
    smart = select_passages(page, ["cash rate decision"], k=2, rerank=rerank)
    assert asked and "4.85" in smart[0]["text"] and smart[0]["reason"] == "query"
    assert "4.85" not in plain[0]["text"]

    def broken(query, docs):
        raise RuntimeError("busy")
    assert select_passages(page, ["cash rate decision"], k=2, rerank=broken) == plain
    short = "The cash rate is 4.85 per cent."
    assert select_passages(short, ["cash rate"], k=2, rerank=broken) == select_passages(short, ["cash rate"], k=2)


def test_the_chat_reranker_is_off_unless_asked_for(fr, monkeypatch):
    from prophet_agent.tools import research_tools
    monkeypatch.delenv("PROPHET_FR_RERANK", raising=False)
    assert research_tools._reranker() is None
    monkeypatch.setenv("PROPHET_FR_RERANK", "1")
    assert callable(research_tools._reranker())


def test_a_402_with_an_empty_body_says_the_gateway_needs_credit(monkeypatch):
    """The gateway answered 402 with no message (seen live on 2026-12-17): the error must say what to do, not 'http_402:'."""
    import io
    import urllib.error

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", {}, io.BytesIO(b""))
    monkeypatch.setenv("FREEROUTE_API_KEY", KEY)
    monkeypatch.setattr(freerouter.urllib.request, "urlopen", refuse)
    with pytest.raises(freerouter.FreeRouterError) as info:
        freerouter._post("/search", {"query": "x"}, 5)
    assert info.value.status == 402
    assert "needs credit" in str(info.value)
    assert KEY not in str(info.value)
