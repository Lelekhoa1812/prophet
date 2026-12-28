"""timesfm_forecast and forecast_report read series and period, the names backtest_series already reads.

Live GOLD f27de9ee copied those neighbouring names onto the forecast tools. The backtest ran; the forecast was refused
as unknown arguments. A different model name is still refused.
"""
from __future__ import annotations

import numpy as np
import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools.report_tool import _run as report_run
from prophet_agent.tools.timesfm_tool import _run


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


def test_timesfm_forecast_reads_series_and_period(stub_engine):
    out = _run({"series": list(range(40)), "horizon": 3, "period": 12}, "k")
    assert len(out["point"]) == 3
    assert "season" in out["config"]["ignored_arguments"]


def test_forecast_report_reads_series_and_period(stub_engine):
    out = report_run({"series": list(range(40)), "horizon": 3, "period": 12, "title": "Gold"}, "k")
    assert len(out["forecast"]["point"]) == 3
    assert out["files"]


def test_timesfm_forecast_still_refuses_a_different_model_name_with_series(stub_engine):
    with pytest.raises(ValueError, match="unknown arguments"):
        _run({"series": list(range(40)), "horizon": 3, "model": "other"}, "k")
