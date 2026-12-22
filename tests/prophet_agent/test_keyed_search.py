"""Search and page reading on the owner's own keys: which key is asked, when one rests, the daily cap, and the way back to free."""
from __future__ import annotations

import io
import urllib.error

import pytest

from prophet_agent.research import fetch, freerouter, keyed, search

ROW = {"title": "Building Activity", "url": "https://www.abs.gov.au/building-activity"}


@pytest.fixture()
def keys(monkeypatch, tmp_path):
    """Two keys an engine, a private budget file and a recording transport answered by ``answer``."""
    env = {f"{e.upper()}_API_KEY_{n}": f"{e}-{n}" for e in keyed.ENGINES for n in (1, 2)}
    monkeypatch.setattr(freerouter, "_env", lambda: env)
    monkeypatch.setattr(keyed, "_budget_path", lambda: tmp_path / "keyed.json")
    keyed.reset()
    sent: list[tuple[str, str, dict]] = []

    class Box:
        calls = sent
        env_ = env

        @staticmethod
        def answer(url, key, body):
            return {"results": [ROW], "data": {"web": [ROW], "news": [ROW]}}

    def post(url, headers, body):
        key = headers.get("x-api-key") or headers["Authorization"].removeprefix("Bearer ")
        sent.append((url, key, body))
        return Box.answer(url, key, body)

    monkeypatch.setattr(keyed, "_post", post)
    yield Box
    keyed.reset()


def refuse(code, **headers):
    raise urllib.error.HTTPError("https://api", code, "no", headers, io.BytesIO(b""))


def test_calls_take_turns_between_the_keys(keys):
    for _ in range(3):
        assert keyed.search("exa", "building activity")[0]["href"] == ROW["url"]
    assert [k for _, k, _ in keys.calls] == ["exa-1", "exa-2", "exa-1"]


@pytest.mark.parametrize("code", [401, 402, 429, 432, 503])
def test_a_refused_key_rests_and_the_next_answers_the_same_call(keys, code):
    keys.answer = staticmethod(lambda url, key, body: refuse(code) if key == "tavily-1" else {"results": [ROW]})
    assert keyed.search("tavily", "wages")
    keyed.search("tavily", "wages again")
    keyed.search("tavily", "wages once more")
    assert [k for _, k, _ in keys.calls].count("tavily-1") == 1, "a resting key is not asked again"


def test_no_key_left_is_an_error_without_a_key_in_it(keys):
    keys.answer = staticmethod(lambda url, key, body: refuse(402))
    with pytest.raises(keyed.KeyedError) as err:
        keyed.search("firecrawl", "wages")
    assert "firecrawl-1" not in str(err.value) and not err.value.transient


def test_a_bad_request_is_not_sent_to_every_key(keys):
    keys.answer = staticmethod(lambda url, key, body: refuse(400))
    with pytest.raises(keyed.KeyedError):
        keyed.search("exa", "wages")
    assert len(keys.calls) == 1


def test_the_daily_cap_is_shared_by_the_engines_and_stops_before_sending(keys):
    keys.env_["PROPHET_KEYED_PER_DAY"] = "2"
    keyed.search("exa", "a")
    keyed.search("tavily", "b")
    with pytest.raises(keyed.KeyedError, match="cap of 2"):
        keyed.search("firecrawl", "c")
    assert len(keys.calls) == 2 and keyed.used_today() == 2


def test_a_site_query_and_a_time_limit_become_the_engines_own_filters(keys):
    keyed.search("exa", "site:abs.gov.au building activity", timelimit="y")
    keyed.search("tavily", "site:abs.gov.au building activity", timelimit="w", kind="news")
    keyed.search("firecrawl", "site:abs.gov.au building activity", timelimit="m")
    exa, tavily, fire = (b for _, _, b in keys.calls)
    assert (exa["query"], exa["includeDomains"]) == ("building activity", ["abs.gov.au"]) and exa["startPublishedDate"]
    assert (tavily["include_domains"], tavily["time_range"], tavily["topic"]) == (["abs.gov.au"], "week", "news")
    assert fire["query"] == "building activity site:abs.gov.au" and fire["tbs"] == "qdr:m"


def test_keyed_engines_go_first_and_start_with_a_different_one_each_time(keys):
    firsts = [search.configured_backends()[0] for _ in range(3)]
    assert sorted(firsts) == sorted(keyed.ENGINES)
    assert search.configured_backends()[3:3 + len(search.DEFAULT_BACKENDS)] == search.DEFAULT_BACKENDS


def test_a_search_falls_back_to_the_free_engines_when_the_keys_are_spent(keys, monkeypatch, tmp_path):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path / "cache"))
    keys.answer = staticmethod(lambda url, key, body: refuse(402))
    monkeypatch.setattr(search, "_bing_news", lambda q, **k: [{"title": "Building activity rises", "href": f"https://x.test/{i}",
                                                              "body": "building activity"} for i in range(5)])
    search.reset_backend_health()
    got = search.web_search("building activity", backoff_s=0)
    assert got and got.backend == "bingweb"
    assert any("no exa key answered" in d for d in got.diagnostics)


def test_a_walled_page_is_read_with_tavily_then_firecrawl_and_says_so(keys, tmp_path):
    text = "Total number of dwelling units commenced rose 3.1% in the September quarter. " * 8

    def answer(url, key, body):
        return {"results": [{"raw_content": "short"}]} if "tavily" in url else {"data": {"markdown": text, "metadata": {"title": "ABS"}}}

    keys.answer = staticmethod(answer)
    failed = fetch._failed("https://www.abs.gov.au/x", "HTTP 403")
    page = fetch.reader_page("https://www.abs.gov.au/x", failed, cache_dir=tmp_path)
    assert page.ok and "3.1%" in page.text and page.note.startswith("read through firecrawl's page reader")
    assert fetch.reader_page("https://www.abs.gov.au/x", failed, cache_dir=tmp_path).cached


def test_switched_off_or_without_keys_nothing_is_sent(keys):
    keys.env_["PROPHET_KEYED_SEARCH"] = "0"
    assert keyed.configured() == ()
    with pytest.raises(keyed.KeyedError):
        keyed.search("exa", "a")
    assert not keys.calls


def test_a_spent_cap_is_said_plainly_and_is_not_an_engine_cooling_down(keys, monkeypatch, tmp_path):
    """Mission HOUSING (2026-12-22): every researcher read "cooling down" and reported that nothing could be found."""
    from prophet_agent.tools import research_tools
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path / "cache"))
    keys.env_["PROPHET_KEYED_PER_DAY"] = "1"
    rows = [{"title": "RBA holds the cash rate", "href": f"https://x.test/{i}", "body": "rba cash rate"} for i in range(5)]
    monkeypatch.setattr(search, "_bing_news", lambda q, **k: rows)
    search.reset_backend_health()
    assert "search_limit" not in research_tools._limits({})
    keyed.search("exa", "a")
    assert keyed.spent() and keyed.configured() == ()
    out = research_tools.web_search_tool({"query": "RBA cash rate", "kind": "news"}, "k")
    assert "allowance" in out["search_limit"] and len(keys.calls) == 1
    assert not {"exa", "tavily", "firecrawl"} & set(search.backend_health())


def test_a_data_question_is_one_paid_search_unless_it_finds_too_little(keys, monkeypatch, tmp_path):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path / "cache"))
    many = [{"title": f"House prices {i}", "url": f"https://stats{i}.test/house-prices"} for i in range(8)]
    keys.answer = staticmethod(lambda url, key, body: {"results": many, "data": {"web": many}})
    search.reset_backend_health()
    assert len(search.discover("Sydney house price index quarterly data csv", backoff_s=0)) >= 4
    assert len(keys.calls) == 1
    keys.answer = staticmethod(lambda url, key, body: {"results": many[:1], "data": {"web": many[:1]}})
    search.discover("Melbourne house price index quarterly data csv", backoff_s=0, backends=keyed.ENGINES)
    assert len(keys.calls) > 4, "a thin answer still gets the other wordings"


def test_official_pages_picked_by_keyword_do_not_join_a_search_that_worked(monkeypatch):
    from prophet_agent.tools import research_tools
    hits = [search.Hit(title=f"RBA cash rate {i}", url=f"https://bank{i}.test/cash-rate", snippet="cash rate", source="", backend="exa") for i in range(2)]
    for found, registry in ((hits, False), ([], True)):
        monkeypatch.setattr(research_tools, "web_search", lambda q, **k: search.SearchResult(found, backend="exa"))
        out = research_tools.web_search_tool({"query": "RBA cash rate decision"}, "k")
        assert any(h["source"] == "registry" for h in out["hits"]) is registry


def test_a_refused_call_is_not_counted_and_an_unanswered_one_is(keys):
    """Five missions together were rate limited, each refusal counted as a search, and the day's cap went in 28 minutes."""
    keys.answer = staticmethod(lambda url, key, body: refuse(429) if key == "exa-1" else {"results": [ROW]})
    keyed.search("exa", "wages")
    assert len(keys.calls) == 2 and keyed.used_today() == 1

    def silent(url, key, body):
        raise TimeoutError

    keys.answer = staticmethod(silent)
    with pytest.raises(keyed.KeyedError):
        keyed.search("tavily", "wages")
    assert keyed.used_today() == 3, "no answer came back, so the two calls may have been charged"


def test_a_page_neither_reader_could_open_is_not_paid_for_again(keys, tmp_path, monkeypatch):
    monkeypatch.setattr(freerouter, "configured", lambda: False)
    monkeypatch.setattr(freerouter, "extract", lambda url: (_ for _ in ()).throw(freerouter.FreeRouterError("off")))
    keys.answer = staticmethod(lambda url, key, body: {"results": [], "data": {}})
    failed = fetch._failed("https://www.example.org/x", "HTTP 403")
    assert fetch.reader_page("https://www.example.org/x", failed, cache_dir=tmp_path) is None
    asked = len(keys.calls)
    assert fetch.reader_page("https://www.example.org/x", failed, cache_dir=tmp_path) is None
    assert asked == 2 and len(keys.calls) == asked


def test_a_busy_reader_is_asked_again_later(keys, tmp_path, monkeypatch):
    monkeypatch.setattr(freerouter, "extract", lambda url: (_ for _ in ()).throw(freerouter.FreeRouterError("off")))
    keys.answer = staticmethod(lambda url, key, body: refuse(503))
    failed = fetch._failed("https://www.example.org/x", "HTTP 403")
    assert fetch.reader_page("https://www.example.org/x", failed, cache_dir=tmp_path) is None
    keyed._RESTING.clear()
    asked = len(keys.calls)
    fetch.reader_page("https://www.example.org/x", failed, cache_dir=tmp_path)
    assert len(keys.calls) > asked
