"""The harness repairs broken steps. It does not choose the next research or forecast tool.

Architecture section 13 (2026-12-22): the model writes the research plan, and code starts no research lane. The helpers
that know how to assemble an official series or score drivers stay available; the lead calls them when the question needs
them.
"""
from prophet_agent.runtime.goal import _harness_plan
from prophet_agent.runtime.runner import Tool


def _tools(*names: str) -> dict:
    return {n: Tool(n, lambda a, k: {}, idempotent=True) for n in names}


INSPECT = {"kind": "tool", "tool": "inspect_data", "result": {"ok": True}, "args": {}}
BACKTEST = {"kind": "tool", "tool": "backtest_series",
            "args": {"source": {"run_id": "r1", "file": "out/series.json"}, "horizon": 24},
            "result": {"ok": True}}
FORECAST = {"kind": "tool", "tool": "forecast_report",
            "args": {"source": {"run_id": "r1", "file": "out/series.json"}, "horizon": 24, "centre": "combination"}}


def test_the_harness_does_not_assemble_the_vietnam_series_for_the_planner():
    tools = _tools("official_series")
    g = "Find Vietnam's monthly unemployment rate from public sources and forecast it month by month over the next 2 years"
    assert _harness_plan(g, [], tools) is None


def test_the_harness_does_not_read_the_market_or_scan_drivers_for_the_planner():
    tools = _tools("market_benchmark", "driver_scan", "official_outlook", "event_calendar", "recession_probability",
                   "inspect_data", "backtest_series")
    g = "Forecast the S&P 500 daily close over the next 2 years"
    assert _harness_plan(g, [INSPECT, BACKTEST], tools) is None


def test_the_harness_does_not_read_risk_indices_or_force_a_combination_centre():
    tools = _tools("risk_regime", "forecast_report", "backtest_series", "inspect_data")
    g = "Find Australia's monthly unemployment rate and forecast it month by month over the next 2 years"
    assert _harness_plan(g, [INSPECT, BACKTEST, FORECAST], tools) is None


def test_the_harness_does_not_fan_out_panel_slices_before_the_planner_asks():
    tools = _tools("inspect_data", "sandbox_python")
    inspect = {"kind": "tool", "tool": "inspect_data", "args": {}, "result": {"file": "a.csv", "profile": {"columns": [
        {"kind": "text", "name": "station", "unique": 12},
        {"kind": "time", "name": "date", "duplicate_timestamps": 16071},
        {"kind": "number", "name": "pm25"}]}}}
    assert _harness_plan("Forecast PM2.5 for every station", [inspect], tools) is None
