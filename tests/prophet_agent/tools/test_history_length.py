"""timesfm_forecast records how many observations the forecast started from, so later actuals can be aligned to it.
The engine is stubbed; no model is loaded."""
from __future__ import annotations

import numpy as np

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.tracking import history_digest
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools.timesfm_tool import _run


class _Stub:
    checkpoint = "stub-checkpoint"
    global_context = 16
    last_quantile_crossings = None

    def forecast_batch(self, series_list, horizon):
        n = len(series_list)
        point = np.stack([np.full(horizon, float(np.asarray(x)[-1])) for x in series_list])
        q = np.tile(np.linspace(0, 8, 9), (n, horizon, 1))
        return Forecast(point, q)


def test_a_single_series_forecast_records_the_length_of_the_history_it_started_from(monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _Stub()))
    out = _run({"values": [float(i) for i in range(20)], "horizon": 3}, "k-history")
    assert out["history_length"] == 20
    assert out["history_sha256"] == history_digest([float(i) for i in range(20)])
    assert out["last_observed"]["value"] == 19.0
