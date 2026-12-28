"""Live missions of 2026-12-28 refused neighbouring names and empty optional fields.

The tools read those names. A call that still names no page, no dates or no symbol is refused.
"""
from __future__ import annotations

import pytest

from prophet_agent.research.fetch import Page
from prophet_agent.runtime.capabilities import load_tools_tool
from prophet_agent.runtime.context_workspace import ContextWorkspace
from prophet_agent.runtime.runner import Tool
from prophet_agent.research.search import Hit, SearchResult
from prophet_agent.tools import default_tools
from prophet_agent.tools import opendata_tools as od
from prophet_agent.tools import research_tools as rt
from prophet_agent.tools.arguments import settle
from prophet_agent.tools.context_tool import context_files_tool


def test_web_fetch_reads_the_first_url_when_the_planner_sent_urls(monkeypatch):
    seen = []

    def fake(url, **kwargs):
        seen.append(url)
        return Page(url=url, final_url=url, title="Barron's", text="S&P 500 close 7349", ok=True, sha256="abc")

    monkeypatch.setattr(rt, "fetch_page", fake)
    tool, _ = {t.name: (t, spec) for t, spec in rt.tools()}["web_fetch"]
    out = tool.fn({"urls": ["https://www.barrons.com/livecoverage/stock-market-news-today-122426"]}, "k")
    assert out["ok"] is True
    assert seen == ["https://www.barrons.com/livecoverage/stock-market-news-today-122426"]


def test_web_fetch_with_a_url_and_empty_queries_reads_the_page(monkeypatch):
    monkeypatch.setattr(rt, "fetch_page", lambda url, **kw: Page(
        url=url, final_url=url, title="Mint", text="Gold price forecast 2027", ok=True, sha256="def"))
    tool, _ = {t.name: (t, spec) for t, spec in rt.tools()}["web_fetch"]
    out = tool.fn({"url": "https://www.livemint.com/gold", "queries": []}, "k")
    assert out["ok"] is True
    assert "Gold price" in (out.get("text") or "")


def test_web_fetch_still_refuses_a_call_with_no_page():
    tool, _ = {t.name: (t, spec) for t, spec in rt.tools()}["web_fetch"]
    with pytest.raises(ValueError, match="url"):
        tool.fn({"urls": []}, "k")


def test_settle_reads_the_first_of_several_search_queries():
    # Live EPL 84cdd371 (2026-12-28): web_search was sent queries, a list of several angles, and refused.
    got = settle({"queries": ["Premier League wage freeze", "club commercial revenue"]},
                 {"query", "kind", "max_results", "recency"})
    assert got["query"] == "Premier League wage freeze"


def test_settle_reads_the_first_url_when_the_planner_sent_urls():
    # Live GPR 4f08ce3b (2026-12-28): web_fetch was sent urls and queries, and refused for a missing url.
    got = settle({"urls": ["https://en.wikipedia.org/wiki/Opinion_polling_for_the_next_Australian_federal_election"],
                  "queries": ["polling"]},
                 {"url", "queries", "max_chars", "start", "render"})
    assert got["url"] == "https://en.wikipedia.org/wiki/Opinion_polling_for_the_next_Australian_federal_election"


def test_the_live_web_search_reads_the_first_of_several_queries(monkeypatch):
    seen = []

    def fake(query, **kwargs):
        seen.append(query)
        return SearchResult([Hit(title="Wages", url="https://example.com/wages", snippet="s", rank=1, backend="bing")],
                            backend="bing")

    monkeypatch.setattr(rt, "web_search", fake)
    monkeypatch.setattr(rt, "discover", lambda query, **kw: fake(query))
    out = default_tools()["web_search"].fn(
        {"queries": ["Premier League wage freeze cuts renegotiation", "club commercial revenue announcements"]}, "k")
    assert seen[0] == "Premier League wage freeze cuts renegotiation"
    assert out.get("hits") or out.get("results") or out.get("ok") is not False


def test_the_live_web_fetch_reads_the_first_url_when_the_planner_sent_urls(monkeypatch):
    seen = []

    def fake(url, **kwargs):
        seen.append(url)
        return Page(url=url, final_url=url, title="Polling", text="Labor primary vote", ok=True, sha256="abc")

    monkeypatch.setattr(rt, "fetch_page", fake)
    out = default_tools()["web_fetch"].fn(
        {"queries": ["latest polling figures"],
         "urls": ["https://en.wikipedia.org/wiki/Opinion_polling_for_the_next_Australian_federal_election"]}, "k")
    assert out["ok"] is True
    assert seen == ["https://en.wikipedia.org/wiki/Opinion_polling_for_the_next_Australian_federal_election"]


def test_the_live_web_fetch_still_refuses_queries_with_no_page():
    with pytest.raises(ValueError, match="url"):
        default_tools()["web_fetch"].fn({"queries": ["ONS CPI November 2026"]}, "k")


def test_download_market_prices_reads_start_date_and_end_date(tmp_path, monkeypatch):
    monkeypatch.setattr(od.market, "fetch_daily_prices", lambda s, a, b: {
        "ok": True, "csv": b"date,close\n2026-01-01,1.0\n2026-01-02,2.0\n", "endpoint": "https://x.test/SP500",
        "source": "yahoo", "retrieved_at": 1.0, "returned_symbol": s, "entity_check": "ok", "currency": "USD",
        "exchange": "INDEX", "failed": [], "row_count": 2, "first_date": a, "last_date": b})
    tool = od.download_market_prices_tool(od.OpenDataContext(od.DatasetStore(tmp_path), None), od.LiveMounts(None))
    out = tool.fn({"symbol": "SP500", "start_date": "2026-01-01", "end_date": "2026-01-02"}, "k")
    assert out["symbol"] == od.market.normalise_symbol("SP500")
    assert out["provenance"]["start"] == "2026-01-01"
    assert out["provenance"]["end"] == "2026-01-02"


def test_download_market_prices_still_refuses_a_call_with_no_dates(tmp_path):
    tool = od.download_market_prices_tool(od.OpenDataContext(od.DatasetStore(tmp_path), None), od.LiveMounts(None))
    with pytest.raises(Exception, match="missing arguments"):
        tool.fn({"symbol": "SP500"}, "k")


def test_load_tools_treats_null_group_and_limit_as_omitted():
    offered = {n: Tool(n, lambda a, k: {}, doc=f"{n}()", title=n) for n in ("web_fetch", "web_search")}
    load = load_tools_tool(offered).fn
    got = load({"names": ["web_fetch", "web_search"], "group": None, "limit": None}, "k")
    assert [t["name"] for t in got["tools"]] == ["web_fetch", "web_search"]


def test_context_files_write_without_description_or_purpose_still_stores_the_file(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    tool = context_files_tool(None, "m1", "main", workspace=ws, notebook_id="nb1")
    out = tool.fn({"action": "write", "path": "notes/scan.md", "content": "S&P 500 close 7349"}, "k")
    assert out.get("path") == "notes/scan.md" or "scan.md" in str(out)
    read = tool.fn({"action": "read", "path": "notes/scan.md"}, "k2")
    assert "7349" in str(read)


def test_series_detail_states_the_stored_page_without_ordering_a_call():
    from prophet_agent.runtime import contracts
    history = [
        {"kind": "tool", "tool": "download_web_data", "args": {"url": "https://example.com/table.html"},
         "error": "the body is html"},
        {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://example.com/table.html"},
         "result": {"ok": True, "url": "https://example.com/table.html"}},
    ]
    detail = contracts.series_item_detail(history)
    assert "extract_page_tables" in detail
    assert not detail.lower().startswith("call ")
    assert "call extract_page_tables" not in detail
