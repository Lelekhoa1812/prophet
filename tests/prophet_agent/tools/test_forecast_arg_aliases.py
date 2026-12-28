"""Live GOLD f27de9ee copied forecast_report arguments onto timesfm_forecast, and wrote backtest_series with series/period.

Those calls were refused as unknown arguments. The forecast and the backtest still run; unused names are recorded as ignored.
A different model name is still refused.
"""
from __future__ import annotations

import numpy as np
import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools import data_tools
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


def test_timesfm_forecast_accepts_the_forecast_report_names_and_records_them_ignored(stub_engine):
    out = _run({"values": list(range(40)), "horizon": 3, "goal": "gold next year", "title": "Gold",
                "calibrate": False, "tilt": False}, "k")
    assert len(out["point"]) == 3
    ignored = out["config"]["ignored_arguments"]
    assert set(ignored) >= {"goal", "title", "calibrate", "tilt"}


def test_timesfm_forecast_still_refuses_a_different_model_name(stub_engine):
    with pytest.raises(ValueError, match="unknown arguments"):
        _run({"values": list(range(40)), "horizon": 3, "model": "other"}, "k")


def test_backtest_series_reads_series_period_and_origins(stub_engine, monkeypatch):
    seen = {}

    def wrapped(series, horizon, n_origins, season, control, combine, price, dates=None, freq_hint=None):
        seen.update(n=len(series), horizon=horizon, n_origins=n_origins, season=season)
        return {"ok": True, "n": len(series), "season_used": season or 12}

    monkeypatch.setattr(data_tools, "_rolling_with_price", wrapped)
    out = data_tools._backtest({
        "series": list(range(40)), "horizon": 3, "origins": 4, "period": 12,
        "methods": ["naive", "drift"], "name": "Gold monthly backtest",
        "carry": [{"file": "out/x.json"}],
    }, "k")
    assert out["ok"] is True
    assert seen == {"n": 40, "horizon": 3, "n_origins": 4, "season": 12}
