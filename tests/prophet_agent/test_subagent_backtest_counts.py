"""A sub-agent's backtest counts for the lead's forecast when both used the same saved series.

Motivation vs Logic
Motivation (panel round 20270101-101614, SPX): the lead built the forecast pack and a sub-agent ran the walk-forward
backtest on the same saved series file. The check read the lead's own calls only and ended the mission partial with "never
compared with the simple baselines". Three of the five such failures since 27 December were this.
Logic: the same saved file of the same run is the same series. A backtest of another series still does not count, and the
lead's own backtest stays the one judged when there is one.
"""
from __future__ import annotations

from prophet_agent.runtime import contracts

SERIES = {"run_id": "410ab8d1", "file": "out/sp500_series.json"}
OTHER = {"run_id": "410ab8d1", "file": "out/earnings.json"}


def _forecast(source=SERIES, rule="combination"):
    return {"kind": "tool", "tool": "forecast_report", "args": {"source": source, "horizon": 24},
            "result": {"forecast": {"horizon": 24, "point": [1.0] * 24, "centre": {"rule": rule}}}}


def _backtest(source=SERIES, timesfm=1.32, drift=1.36, **extra):
    return {"kind": "tool", "tool": "backtest_series", "args": {"source": source, "horizon": 24},
            "result": {"horizon": 24, "best_baseline": "drift",
                       "models": {"timesfm": {"mase": timesfm}, "drift": {"mase": drift}}, **extra}}


def _agent(*evidence):
    return {"kind": "subagent", "agent_id": "a4", "evidence": list(evidence)}


def _compared(history):
    return next(c for c in contracts.check_evidence(history) if c["name"] == "baseline_compared")


def test_a_sub_agents_backtest_of_the_same_series_counts():
    assert _compared([_agent(_backtest()), _forecast()])["ok"] is True


def test_a_nested_sub_agents_backtest_counts():
    assert _compared([_agent(_agent(_backtest())), _forecast()])["ok"] is True


def test_a_backtest_of_another_series_does_not_count():
    check = _compared([_agent(_backtest(source=OTHER)), _forecast()])
    assert check["ok"] is False and "no successful backtest" in check["detail"]


def test_a_failed_backtest_does_not_count():
    failed = {**_backtest(), "result": {"ok": False, "error": "too few points"}}
    assert _compared([_agent(failed), _forecast()])["ok"] is False


def test_typed_values_are_not_taken_to_be_the_same_series():
    typed = {"kind": "tool", "tool": "backtest_series", "args": {"values": [1, 2, 3]}, "result": _backtest()["result"]}
    forecast = {**_forecast(), "args": {"values": [4, 5, 6]}}
    assert _compared([_agent(typed), forecast])["ok"] is False


def test_the_sub_agents_backtest_is_judged_like_the_leads():
    worse = _backtest(timesfm=2.0, drift=1.0, verdict="baseline_better")
    check = _compared([_agent(worse), _forecast(rule="timesfm")])
    assert check["ok"] is False and "switch the centre" in check["detail"]


def test_the_leads_own_backtest_stays_the_one_judged():
    own = _backtest(timesfm=1.0, drift=2.0)
    theirs = _backtest(timesfm=2.0, drift=1.0, verdict="baseline_better")
    assert _compared([_agent(theirs), own, _forecast(rule="timesfm")])["ok"] is True
