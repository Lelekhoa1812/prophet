"""search: backend cascade, diagnostics, cache TTL, URL normalising and validation. ddgs is replaced; no network."""
import json
import time

import pytest

import ddgs
from ddgs.exceptions import DDGSException
from prophet_agent.research import search
from prophet_agent.research.search import normalise_url, web_search


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("PROPHET_SEARCH_BACKENDS", raising=False)
    search.reset_backend_health()   # cooldowns are per process; one test must not cool a backend for the next
    return tmp_path / "cache"


class FakeDDGS:
    """Stands in for ddgs.DDGS. ``plan`` maps a backend name to a list of rows, or to an exception to raise."""
    calls = []
    plan = {}

    def __init__(self, *args, **kwargs):
        pass

    def _answer(self, kind, query, **kwargs):
        backend = kwargs["backend"]
        FakeDDGS.calls.append((kind, backend))
        outcome = FakeDDGS.plan.get(backend, [])
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def text(self, query, **kwargs):
        return self._answer("text", query, **kwargs)

    def news(self, query, **kwargs):
        return self._answer("news", query, **kwargs)


@pytest.fixture
def fake_ddgs(monkeypatch):
    FakeDDGS.calls = []
    FakeDDGS.plan = {}
    monkeypatch.setattr(ddgs, "DDGS", FakeDDGS)
    # The native backends (bingnews) answer from the same plan, so no test reaches the network.
    monkeypatch.setattr(search, "_native_rows", lambda kind, query, backend, **kw: FakeDDGS()._answer(kind, query, backend=backend))
    return FakeDDGS


ROWS = [
    {"title": "Oil outlook", "href": "https://www.eia.gov/outlook?utm_source=x", "body": "Brent to average 80."},
    {"title": "Oil news", "href": "https://www.reuters.com/markets/oil", "body": "Prices rose."},
]


def test_the_cascade_passes_over_empty_and_failing_backends(fake_ddgs):
    fake_ddgs.plan = {"auto": [], "bing": RuntimeError("blocked"), "google": ROWS}
    result = web_search("WTI crude oil price outlook", backoff_s=0, use_cache=False, backends=("auto", "bing", "google"))
    assert result.backend == "google"
    assert [h.url for h in result] == ["https://www.eia.gov/outlook", "https://www.reuters.com/markets/oil"]
    assert [h.rank for h in result] == [1, 2]
    assert any("auto: no results" in d for d in result.diagnostics)
    assert any("bing: RuntimeError" in d for d in result.diagnostics)
    assert [b for _, b in fake_ddgs.calls] == ["auto", "bing", "google"]


def test_cascade_survives_ddgs_exceptions(fake_ddgs):
    fake_ddgs.plan = {"auto": DDGSException("no backend"), "bing": TimeoutError("slow"), "google": ROWS}
    result = web_search("oil", backoff_s=0, use_cache=False)
    assert result.backend == "google" and len(result) == 2


def test_all_backends_failing_returns_empty_with_diagnostics(fake_ddgs):
    fake_ddgs.plan = {name: DDGSException("nope") for name in search.DEFAULT_BACKENDS}
    result = web_search("q", backoff_s=0, use_cache=False)
    assert result == [] and result.backend is None
    assert len(result.diagnostics) == len(search.DEFAULT_BACKENDS) + 1
    assert "every backend failed" in result.diagnostics[-1]


def test_backend_list_can_come_from_environment(fake_ddgs, monkeypatch):
    monkeypatch.setenv("PROPHET_SEARCH_BACKENDS", "yahoo, mojeek")
    fake_ddgs.plan = {"yahoo": [], "mojeek": ROWS}
    result = web_search("oil", backoff_s=0, use_cache=False)
    assert result.backend == "mojeek"
    assert [b for _, b in fake_ddgs.calls] == ["yahoo", "mojeek"]


def test_cache_hit_avoids_a_second_live_call(fake_ddgs):
    fake_ddgs.plan = {"bing": ROWS}
    first = web_search("oil", backends=["bing"], backoff_s=0)
    calls_after_first = len(fake_ddgs.calls)
    second = web_search("oil", backends=["bing"], backoff_s=0)
    assert first.cached is False and second.cached is True
    assert len(fake_ddgs.calls) == calls_after_first
    assert [h.url for h in second] == [h.url for h in first]


def test_empty_answers_are_not_cached(fake_ddgs):
    fake_ddgs.plan = {"bing": []}
    web_search("oil outlook", backends=["bing"], backoff_s=0)
    fake_ddgs.plan = {"bing": ROWS}
    result = web_search("oil outlook", backends=["bing"], backoff_s=0)
    assert result.cached is False and len(result) == 2


def test_news_cache_expires_after_six_hours_but_text_lasts_a_day(fake_ddgs, isolated_cache):
    fake_ddgs.plan = {"bing": ROWS}
    web_search("oil", kind="news", backends=["bing"], backoff_s=0)
    web_search("oil", kind="text", backends=["bing"], backoff_s=0)
    seven_hours_ago = time.time() - 7 * 3600
    for path in (isolated_cache / "search").glob("*.json"):
        data = json.loads(path.read_text())
        data["saved_at"] = seven_hours_ago
        path.write_text(json.dumps(data))
    news = web_search("oil", kind="news", backends=["bing"], backoff_s=0)
    text = web_search("oil", kind="text", backends=["bing"], backoff_s=0)
    assert news.cached is False
    assert text.cached is True


def test_news_hits_keep_date_and_source(fake_ddgs):
    fake_ddgs.plan = {"bing": [{"title": "Cut", "url": "https://www.bbc.co.uk/news/x", "body": "b",
                                "date": "2026-11-20T10:00:00+00:00", "source": "BBC"}]}
    result = web_search("rate cut", kind="news", backends=["bing"], backoff_s=0, use_cache=False)
    assert result[0].date == "2026-11-20T10:00:00+00:00"
    assert result[0].source == "BBC"


def test_normalise_url_drops_tracking_and_fragment():
    assert normalise_url("HTTPS://Example.com/a/?utm_source=x&b=2&utm_medium=y#frag") == "https://example.com/a?b=2"
    assert normalise_url("https://example.com/a?gclid=abc") == "https://example.com/a"


@pytest.mark.parametrize("kwargs", [
    {"query": "  "}, {"query": "x" * 301}, {"query": "ok", "kind": "video"}, {"query": "ok", "max_results": 0},
    {"query": "ok", "max_results": True}, {"query": "ok", "timelimit": "x"},
])
def test_invalid_arguments_are_refused(kwargs):
    with pytest.raises(ValueError):
        web_search(**kwargs)


BING_RSS = b"""<?xml version="1.0" encoding="utf-8" ?><rss version="2.0" xmlns:News="https://www.bing.com/news/search?q=x&amp;format=rss">
<channel><title>x</title>
<item><title>RBA holds the cash rate</title>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=1&amp;url=https%3a%2f%2fwww.rba.gov.au%2fmedia-releases%2f2026%2fmr-26-30.html&amp;c=1</link>
<description>The Board decided to leave the cash rate unchanged.</description><pubDate>Tue, 03 Nov 2026 03:30:00 GMT</pubDate>
<News:Source>Reserve Bank of Australia</News:Source></item>
<item><title>An old story</title><link>https://example.com/old</link><description>old</description>
<pubDate>Mon, 03 Nov 2025 03:30:00 GMT</pubDate></item>
</channel></rss>"""


def test_bing_news_feed_gives_the_article_link_date_and_source(monkeypatch):
    asked = []
    monkeypatch.setattr(search, "_http_get", lambda url: asked.append(url) or BING_RSS)
    rows = search._bing_news("RBA cash rate", timelimit=None, region="au-en", max_results=5)
    assert rows[0] == {"title": "RBA holds the cash rate", "href": "https://www.rba.gov.au/media-releases/2026/mr-26-30.html",
                       "body": "The Board decided to leave the cash rate unchanged.", "date": "2026-11-03",
                       "source": "Reserve Bank of Australia"}
    assert "setmkt=en-AU" in asked[0] and "format=rss" in asked[0]
    hits = search._to_hits(rows, "text", "bingnews")
    assert hits[0].date == "2026-11-03" and hits[0].source == "Reserve Bank of Australia"


def test_bing_news_feed_drops_items_older_than_the_time_limit(monkeypatch):
    monkeypatch.setattr(search, "_http_get", lambda url: BING_RSS)
    monkeypatch.setattr(search, "TIMELIMIT_DAYS", {"y": 100_000, "d": 1})
    assert len(search._bing_news("x", timelimit="y", region="wt-wt", max_results=5)) == 2
    assert search._bing_news("x", timelimit="d", region="wt-wt", max_results=5) == []


def test_the_default_cascade_asks_the_web_feed_then_the_news_feed_then_goes_on_while_results_are_thin(fake_ddgs):
    more = [{**r, "href": r["href"].split("?")[0] + "-2"} for r in ROWS]
    fake_ddgs.plan = {"bingweb": RuntimeError("busy"), "bingnews": ROWS, "yahoo": more}
    result = web_search("WTI crude oil price outlook", backoff_s=0, use_cache=False)
    assert result.backend == "bingnews" and len(result) == 4
    assert [b for _, b in fake_ddgs.calls] == ["bingweb", "bingnews", "yahoo"], "four results are enough; no engine after that"


def test_the_web_feed_answers_first_with_the_pages_own_address(monkeypatch):
    """Probe 2026-12-03: every ddgs engine failed on the panel machine while Bing's web search as RSS answered in 0.3 s."""
    asked = []
    monkeypatch.setattr(search, "_http_get", lambda url: asked.append(url) or BING_RSS)
    rows = search._native_rows("text", "RBA cash rate", "bingweb", timelimit=None, region="wt-wt", max_results=5)
    assert asked[0].startswith("https://www.bing.com/search?") and "format=rss" in asked[0]
    assert rows[0]["href"] == "https://www.rba.gov.au/media-releases/2026/mr-26-30.html"
    assert search.DEFAULT_BACKENDS[0] == "bingweb" and "bingweb" in search.NATIVE_BACKENDS


def test_a_backend_gap_grows_on_a_transient_failure_and_shrinks_on_an_answer(monkeypatch):
    monkeypatch.setattr(search, "PACE_S", 1.5)
    search.reset_backend_health()
    search._record("yahoo", "failed", transient=True)
    search._record("yahoo", "failed", transient=True)
    assert search._gap("yahoo") == 6.0
    for _ in range(10):
        search._record("yahoo", "failed", transient=True)
    assert search._gap("yahoo") == search.PACE_MAX_S
    search._record("yahoo", "ok")
    assert search._gap("yahoo") == search.PACE_MAX_S * search.GAP_DECAY
    for _ in range(30):
        search._record("yahoo", "ok")
    assert search._gap("yahoo") == 1.5
    search._record("bing", "failed", transient=False)     # a real refusal is the cooldown's business, not the pace's
    assert search._gap("bing") == 1.5


def test_a_query_that_finds_every_backend_busy_waits_for_the_soonest_slot(fake_ddgs, monkeypatch):
    from prophet_agent.research.netguard import HostThrottle
    clock = {"now": 0.0}
    throttle = HostThrottle(1.5, clock=lambda: clock["now"], sleep=lambda s: clock.__setitem__("now", clock["now"] + s))
    monkeypatch.setattr(search, "_PACE", throttle)
    monkeypatch.setattr(search, "PACE_S", 1.5)
    monkeypatch.setattr(search, "time", type("T", (), {"monotonic": staticmethod(lambda: clock["now"]),
                                                       "sleep": staticmethod(lambda s: None)}))
    throttle._next.update({"auto": 30.0, "google": 25.0})        # both busier than PACE_WAIT_S
    fake_ddgs.plan = {"google": ROWS}
    result = web_search("WTI crude oil price outlook", backoff_s=0.5, use_cache=False, backends=("auto", "google"))
    assert result.backend == "google" and len(result) == 2
    assert any("waited for a free slot" in d for d in result.diagnostics)
    assert [b for _, b in fake_ddgs.calls] == ["google"]


def test_a_saturated_search_tries_fewer_wordings(monkeypatch):
    from prophet_agent.research import search as s
    s.reset_backend_health()
    assert not s.under_load()
    for b in s.configured_backends():
        s._GAPS[b] = 4 * s.PACE_S
    assert s.under_load()
    seen = []

    def fake(variant, **kw):
        seen.append(variant)
        return s.SearchResult([], diagnostics=["x"], tried=[], answered=[])
    s.discover("unemployment rate Australia monthly abs", search=fake)
    assert len(seen) == s.LOADED_VARIANTS
    s.reset_backend_health()
    seen.clear()
    s.discover("unemployment rate Australia monthly abs", search=fake)
    assert len(seen) > s.LOADED_VARIANTS          # an idle search keeps every wording


def test_words_every_backend_refused_are_not_asked_again_at_once(fake_ddgs, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(search, "_clock", lambda: now[0])
    monkeypatch.setattr(search, "PACE_S", 0)               # unpaced: the cascade asks each backend in turn
    fake_ddgs.plan = {b: RuntimeError("blocked") for b in search.DEFAULT_BACKENDS}
    assert len(search.web_search("brent forecast 2027", backoff_s=0, use_cache=True)) == 0
    asked = len(fake_ddgs.calls)
    assert asked > 0
    again = search.web_search("brent forecast 2027", backoff_s=0)
    assert len(again) == 0 and len(fake_ddgs.calls) == asked          # no new call
    assert "not asked again" in " ".join(again.diagnostics)
    assert "Try other wording" not in " ".join(again.diagnostics)
    now[0] += search.NEGATIVE_TTL_S + 1
    search.web_search("brent forecast 2027", backoff_s=0)
    assert len(fake_ddgs.calls) > asked                                # after the window it is asked again


def test_a_native_feed_with_nothing_for_three_queries_is_not_cooled(fake_ddgs):
    """Probe 2026-12-03: three queries in a row that Bing's feed had nothing for (site: queries, off-topic pages) put the best
    backend in a ten-minute cooldown, so the next good query skipped it. An answer with no rows is not a failure of a native feed."""
    search.reset_backend_health()
    fake_ddgs.plan = {"bingweb": [], "bingnews": [], "yahoo": RuntimeError("x")}
    for i in range(4):
        web_search(f"site:example{i}.org nothing here {i}", backoff_s=0, use_cache=False, backends=("bingweb",))
    assert search._cooling_left("bingweb") == 0.0
    assert search.backend_health()["bingweb"]["empty"] == 8      # each site: query is asked twice: as written, then without the operator


def test_a_ddgs_backend_that_answers_empty_three_times_still_cools(fake_ddgs):
    search.reset_backend_health()
    fake_ddgs.plan = {"brave": []}
    for i in range(3):
        web_search(f"nothing {i}", backoff_s=0, use_cache=False, backends=("brave",))
    assert search._cooling_left("brave") > 0


def test_the_web_feed_drops_pages_that_miss_the_query():
    rows = [{"title": "Forms | Federal Circuit and Family Court of Australia", "href": "https://www.fcfcoa.gov.au/forms", "body": "Family law forms"},
            {"title": "Australia China trade dispute raises geopolitical risk", "href": "https://www.abc.net.au/x", "body": "tariffs on exports"}]
    kept = search._on_topic(rows, "Australia geopolitical risk trade disputes China 2026")
    assert [r["href"] for r in kept] == ["https://www.abc.net.au/x"]
    assert search._on_topic(rows, "site:abc.net.au China trade") == [rows[1]]


def test_a_site_query_that_found_nothing_is_asked_again_with_the_host_as_a_word(fake_ddgs, monkeypatch):
    """Round 20261204-164153: 230 of 494 site: queries failed on every backend, 28 of 220 plain ones. The operator is dropped once."""
    asked = []

    def answer(kind, query, backend, **kw):
        asked.append(query)
        if "site:" in query:
            return []
        return [{"title": "Other", "href": "https://example.com/a", "body": "forward EPS growth"},
                {"title": "FactSet insight", "href": "https://insight.factset.com/eps", "body": "forward EPS growth"}]
    monkeypatch.setattr(search, "_native_rows", lambda kind, query, backend, **kw: answer(kind, query, backend))
    out = web_search("site:factset.com S&P 500 forward EPS growth", backoff_s=0, use_cache=False, backends=("bingweb",))
    assert asked == ["site:factset.com S&P 500 forward EPS growth", "S&P 500 forward EPS growth factset.com"]
    assert [h.url for h in out] == ["https://insight.factset.com/eps", "https://example.com/a"]      # the host's own page first
    assert any("asked again with factset.com as a plain word" in d for d in out.diagnostics)
    assert any("1 of 2 rows are from factset.com" in d for d in out.diagnostics)


def test_a_site_query_that_both_forms_fail_is_empty_and_says_so_and_a_plain_query_is_asked_once(fake_ddgs, monkeypatch):
    asked = []
    monkeypatch.setattr(search, "_native_rows", lambda kind, query, backend, **kw: asked.append(query) or [])
    out = web_search("site:ici.org equity fund flows", backoff_s=0, use_cache=False, backends=("bingweb",))
    assert list(out) == [] and len(asked) == 2 and any("plain word" in d for d in out.diagnostics)
    asked.clear()
    web_search("equity fund flows", backoff_s=0, use_cache=False, backends=("bingweb",))
    assert len(asked) == 1
