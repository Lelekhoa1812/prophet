"""Live missions of 2026-12-25 to 2026-12-28 still refused neighbouring names the tools can read.

A call that still names no page, no query or no findings is refused. Unused extra names are dropped.
"""
from __future__ import annotations

from pathlib import Path

import httpx
import numpy as np
import pytest

from prophet_agent.datasets import DatasetStore
from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.opendata import fetch
from prophet_agent.research import netguard
from prophet_agent.research.search import SearchResult
from prophet_agent.runtime.context_workspace import ContextWorkspace
from prophet_agent.tools import data_tools
from prophet_agent.tools import opendata_tools as od
from prophet_agent.tools import research_tools as rt
from prophet_agent.tools.context_tool import context_files_tool
from prophet_agent.tools.fundamentals_tool import _driver_map
from prophet_agent.tools.timesfm_tool import _run

FIXTURES = Path(__file__).resolve().parent / "opendata" / "fixtures"
CSV_BYTES = (FIXTURES / "open_meteo_daily.csv").read_bytes()
PUBLIC = "93.184.216.34"
WEB_URL = "https://data.example.org/files/daily.csv"


@pytest.fixture
def served(monkeypatch):
    state = {"calls": 0, "body": CSV_BYTES, "content_type": "text/csv", "status": 200}

    def handler(request):
        state["calls"] += 1
        return httpx.Response(state["status"], headers={"content-type": state["content_type"]}, content=state["body"])

    monkeypatch.setattr(fetch, "open_client", lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler),
                                                                              follow_redirects=False))
    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: [PUBLIC])
    return state


class _Mission:
    def __init__(self, root: Path):
        self.store = DatasetStore(root / "datasets")
        self.ids: list[str] = []

    def context(self) -> od.OpenDataContext:
        return od.OpenDataContext(store=self.store, attach=self.ids.append)


@pytest.fixture
def mission(tmp_path):
    return _Mission(tmp_path)


def _finding(**extra):
    row = {"family": "inflation", "signal": "CPI 3.1% y/y", "kind": "researched",
           "direction": "up", "effect": "Board tends to raise the cash rate",
           "evidence": "https://www.rba.gov.au/monetary-policy/about.html"}
    row.update(extra)
    return row


def test_driver_map_plan_reads_an_unknown_domain_from_the_target():
    out = _driver_map({"action": "plan", "domain": "rates",
                       "target": "Reserve Bank of Australia cash rate target, next 5 years"}, "k")
    assert out["domain"] == "policy_rate"
    assert "next" not in out


def test_driver_map_record_drops_unused_pack_fields():
    out = _driver_map({"action": "record", "target": "gold", "findings": [_finding()],
                       "coverage": {}, "files": [], "manifest": {}, "note": "x", "run_id": "a" * 32}, "k")
    assert [f["family"] for f in out["findings"]] == ["inflation"]


def test_web_search_reads_a_queries_list(monkeypatch):
    seen = []
    monkeypatch.setattr(rt, "web_search", lambda q, **kw: seen.append(q) or SearchResult([], backend="bing"))
    tool, _ = {t.name: (t, spec) for t, spec in rt.tools()}["web_search"]
    out = tool.fn({"queries": ["Federal Reserve policy rate December 2026 latest",
                               "US inflation rate December 2026 CPI"]}, "k")
    assert seen[0] == "Federal Reserve policy rate December 2026 latest"
    assert "hits" in out


def test_web_search_still_refuses_an_empty_query():
    tool, _ = {t.name: (t, spec) for t, spec in rt.tools()}["web_search"]
    with pytest.raises(ValueError, match="query"):
        tool.fn({"queries": []}, "k")


def test_web_fetch_drops_passages_per_page(monkeypatch):
    from prophet_agent.research.fetch import Page
    monkeypatch.setattr(rt, "fetch_page", lambda url, **kw: Page(
        url=url, final_url=url, title="Invesco", text="S&P 500 concentration 37.3%", ok=True, sha256="abc"))
    tool, _ = {t.name: (t, spec) for t, spec in rt.tools()}["web_fetch"]
    out = tool.fn({"url": "https://www.invesco.com/us/en/insights/navigating-market-concentration-wisely.html",
                   "queries": ["top 10 weight S&P 500"], "passages_per_page": 6}, "k")
    assert out["ok"] is True


def test_download_web_data_reads_source_as_the_url(served, mission):
    tool = od.download_web_data_tool(mission.context(), od.LiveMounts(None))
    out = tool.fn({"source": WEB_URL}, "k")
    assert out["row_count"] > 0


def test_download_web_data_still_refuses_a_call_with_no_address(mission):
    tool = od.download_web_data_tool(mission.context(), od.LiveMounts(None))
    with pytest.raises(Exception, match="url|missing"):
        tool.fn({"table": 0}, "k")


def test_context_files_reads_space_shared_as_the_mission_shared_scope(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    tool = context_files_tool(None, "m1", "main", workspace=ws, notebook_id="nb1")
    tool.fn({"action": "write", "path": "MEMORY.md", "content": "cash rate 4.85",
             "description": "memory", "purpose": "notes", "scope": "shared"}, "k")
    listed = tool.fn({"action": "list", "path": ".", "space": "shared"}, "k2")
    text = str(listed)
    assert "MEMORY.md" in text


def test_context_files_drops_carry(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    tool = context_files_tool(None, "m1", "main", workspace=ws, notebook_id="nb1")
    tool.fn({"action": "write", "path": "notes.md", "content": "driver map",
             "description": "n", "purpose": "p"}, "k")
    read = tool.fn({"action": "read", "path": "notes.md", "space": "mission",
                    "carry": [{"file": "out/driver_map.csv", "run_id": "a" * 32}]}, "k2")
    assert "driver map" in str(read)


class _StubEngine:
    checkpoint = "stub-checkpoint"
    global_context = 16

    def forecast_batch(self, series_list, horizon):
        n = len(series_list)
        point = np.stack([np.full(horizon, float(np.asarray(x)[-1])) for x in series_list])
        q = np.tile(np.linspace(0, 8, 9), (n, horizon, 1))
        return Forecast(point, q)


@pytest.fixture()
def stub_engine(monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _StubEngine()))


def test_timesfm_forecast_ignores_the_backtest_price_flag(stub_engine):
    out = _run({"values": list(range(40)), "horizon": 3, "price": True, "season": 12}, "k")
    assert len(out["point"]) == 3


def test_backtest_series_drops_metrics(stub_engine, monkeypatch):
    seen = {}

    def wrapped(series, horizon, n_origins, season, control, combine, price, dates=None, freq_hint=None):
        seen.update(n=len(series), horizon=horizon)
        return {"ok": True, "n": len(series), "season_used": season or 12}

    monkeypatch.setattr(data_tools, "_rolling_with_price", wrapped)
    out = data_tools._backtest({
        "series": list(range(40)), "horizon": 3, "origins": 4,
        "methods": ["naive"], "metrics": ["mae", "rmse"],
    }, "k")
    assert out["ok"] is True
    assert seen["n"] == 40
