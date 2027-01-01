"""A backtest that is too short is refused with the call that would cover the forecast.

Motivation vs Logic
Motivation (panel round 20270101-113109, GOLD): the forecast was rebuilt with 13 steps, and the backtest run after it used
12 again. The refusal gave both numbers and not the call.
Logic: the horizon and the series of the delivered forecast are in the record, so the refusal says which backtest to run.
The standard is unchanged.
"""
from __future__ import annotations

from prophet_agent.runtime import contracts

SOURCE = {"run_id": "1b1893", "file": "out/series.json"}


def _history(args):
    return [{"kind": "tool", "tool": "forecast_report", "args": args,
             "result": {"forecast": {"horizon": 13, "point": [1.0] * 13, "centre": {"rule": "naive"}}}},
            {"kind": "tool", "tool": "backtest_series", "args": {**args, "horizon": 12},
             "result": {"horizon": 12, "best_baseline": "naive", "models": {"naive": {"mase": 1.0}}}}]


def _detail(args):
    check = next(c for c in contracts.check_evidence(_history(args)) if c["name"] == "baseline_compared")
    assert check["ok"] is False and check["severity"] == "block"
    return check["detail"]


def test_the_refusal_names_the_horizon_and_the_series():
    detail = _detail({"source": SOURCE, "horizon": 13})
    assert "Run backtest_series with horizon=13" in detail
    assert '{"file": "out/series.json", "run_id": "1b1893"}' in detail


def test_typed_values_are_called_the_same_series():
    assert "Run backtest_series with horizon=13 on the same series" in _detail({"values": [1.0] * 60, "horizon": 13})
