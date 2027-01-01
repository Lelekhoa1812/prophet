"""A sub-agent's backtest counts for the delivered forecast when it ran on the same values, whatever the file is called.

Motivation vs Logic
Motivation (panel round 20270101-123606, GOLD): three sub-agents saved the same 323 monthly prices under three file names. The
lead's forecast read one and a sub-agent's backtest another, so the mission ended "never compared with the simple baselines".
Logic: the forecast and backtest tools record a digest of the values they read. Equal values are the same series; dates are left
out, because one file writes 2026-11 and another 2026-11-30. Other values still do not count.
"""
from __future__ import annotations

import importlib
import json

import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.runtime import contracts
from prophet_agent.tools import series_io

from test_live_arg_aliases import _Engine

# The package also exports functions under these module names.
data_tools, report_tool, timesfm_tool = (importlib.import_module(f"prophet_agent.tools.{n}")
                                         for n in ("data_tools", "report_tool", "timesfm_tool"))

VALUES = [float(100 + (i % 12) * 3 + i) for i in range(48)]


@pytest.fixture
def files(monkeypatch, tmp_path):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _Engine()))
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)

    def save(run: str, name: str, values, dates=None):
        folder = tmp_path / run / "out"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps({"series": values, **({"dates": dates} if dates else {})}))
        return {"run_id": run, "file": f"out/{name}"}

    return save


def _months(form):
    return [f"{2020 + i // 12}-{i % 12 + 1:02d}{form}" for i in range(48)]


def test_the_tools_record_the_same_digest_for_the_same_values(files):
    a = files("a" * 32, "gold_clean.json", VALUES)
    b = files("b" * 32, "gold_price_series.json", [int(v) for v in VALUES], _months("-28"))
    c = files("c" * 32, "other.json", [v + 1 for v in VALUES])
    forecast = timesfm_tool._run({"source": a, "horizon": 3}, "k")
    report = report_tool._run({"source": a, "horizon": 3, "title": "Gold"}, "k2")
    backtest = data_tools._backtest({"source": b, "horizon": 3, "n_origins": 2}, "k3")
    other = data_tools._backtest({"source": c, "horizon": 3, "n_origins": 2}, "k4")
    digest = forecast["series_digest"]
    assert digest and report["forecast"]["series_digest"] == digest and backtest["series_digest"] == digest
    assert other["series_digest"] != digest


def _call(tool, source, result):
    return {"kind": "tool", "tool": tool, "args": {"source": source, "horizon": 12}, "result": result}


def _history(backtest_digest):
    forecast = _call("forecast_report", {"run_id": "a" * 32, "file": "out/monthly.json"},
                     {"forecast": {"horizon": 12, "point": [1.0] * 12, "centre": {"rule": "combination"}, "series_digest": "d1"}})
    backtest = _call("backtest_series", {"run_id": "b" * 32, "file": "out/series.json"},
                     {"horizon": 12, "best_baseline": "drift", "series_digest": backtest_digest,
                      "models": {"timesfm": {"mase": 1.32}, "drift": {"mase": 1.36}}})
    return [{"kind": "subagent", "agent_id": "a20", "evidence": [backtest]}, forecast]


def _compared(history):
    return next(c for c in contracts.check_evidence(history) if c["name"] == "baseline_compared")


def test_a_backtest_of_the_same_values_under_another_name_counts():
    assert _compared(_history("d1"))["ok"] is True


def test_a_backtest_of_other_values_does_not_count():
    check = _compared(_history("d2"))
    assert check["ok"] is False and "no successful backtest" in check["detail"]


def test_records_without_a_digest_do_not_match_each_other():
    history = _history(None)
    history[-1]["result"]["forecast"].pop("series_digest")
    assert _compared(history)["ok"] is False
