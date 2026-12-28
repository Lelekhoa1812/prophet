"""Live planners send series and period to TimesFM tools. control_lab, calibrate_intervals and panel_backtest
still refused those names after timesfm_forecast and backtest_series learned to read them.
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pytest

sys.path.insert(0, __file__.rsplit("/", 1)[0].rsplit("/", 1)[0] + "/forecast")
from test_lab import H, MeanEngine, noise  # noqa: E402

from prophet_agent.forecast.types import Forecast
from prophet_agent.tools import lab_tool, panel_tool, series_io
from prophet_agent.tools.calibrate_tool import _run as calibrate_run


class _CalEngine:
    def forecast(self, series, horizon):
        last = float(series[-1])
        q = np.tile(np.linspace(last - 1, last + 1, 9), (horizon, 1))
        return Forecast(np.full(horizon, last, dtype=np.float32), q.astype(np.float32))


def test_control_lab_reads_series_and_season():
    tool = lab_tool.lab_tool(lambda: MeanEngine())
    x = noise().tolist()
    result = tool.fn({"series": x, "horizon": H, "season": 12, "candidates": ["default"]}, "k")
    assert result["period"] == 12


def test_calibrate_intervals_reads_series_and_period():
    x = [float(v) for v in range(80)]
    result = calibrate_run({"series": x, "horizon": 4, "period": 12, "n_origins": 8}, "k", lambda: _CalEngine())
    assert result["point"]


def test_panel_backtest_reads_period_as_season(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    rid = "a" * 32
    series = {"s0": [float(t) for t in range(30)], "s1": [float(t + 1) for t in range(30)]}
    (tmp_path / rid / "out").mkdir(parents=True)
    (tmp_path / rid / "out" / "series.json").write_text(json.dumps({"series": series}))
    seen = {}

    def fake_panel_backtest(panel, horizon, **kwargs):
        seen["season"] = kwargs.get("season")
        return {"origins": 3, "horizon": horizon, "overall": {"naive": 1.0}, "wins": {"naive": 2},
                "best_overall": "naive", "per_entity": {"s0": {}, "s1": {}}, "coverage_80": {}}

    monkeypatch.setattr(panel_tool.global_gbm, "panel_backtest", fake_panel_backtest)
    panel_tool._run({"source": {"run_id": rid, "file": "out/series.json"}, "horizon": 3, "period": 12},
                    "k", engine_factory=lambda: object())
    assert seen["season"] == 12
