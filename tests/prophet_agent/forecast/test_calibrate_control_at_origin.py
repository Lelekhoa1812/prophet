"""Calibration gives each past origin only the covariates known at that origin.

Defect (audit, calibrate.py calibrate loop): the loop passed the full Control to every past origin, so a future covariate
longer than the history (its values past the horizon are known ahead) leaked into forecasts made from earlier origins. It was
unreachable only because the tools refuse covariates; the loop must call control.at_origin(origin, horizon) as the audit asked.
"""
import numpy as np

from prophet_agent.forecast import calibrate as cal
from prophet_agent.forecast.control import Control
from prophet_agent.forecast.types import Forecast

HORIZON = 6


class _RecordingEngine:
    """A stub engine that records, for each controlled forecast, the history length and the covariate lengths it was given.
    It is not TimesFM and makes no network call."""

    def __init__(self):
        self.calls = []

    def _fc(self, hist, horizon, control):
        hist = np.asarray(hist, dtype=float)
        self.calls.append({
            "history": len(hist),
            "past": len(control.past["p"]) if "p" in control.past else None,
            "future": len(control.future["p"]) if "p" in control.future else None,
        })
        last = float(hist[-1])
        z = np.array([-1.2816, -0.8416, -0.5244, -0.2533, 0.0, 0.2533, 0.5244, 0.8416, 1.2816])
        q = last + 2.0 * z[None, :] * np.ones((horizon, 1))
        return Forecast(np.full(horizon, last, dtype=np.float32), q.astype(np.float32))

    def forecast(self, hist, horizon):
        raise AssertionError("with a covariate control the calibration must use forecast_controlled")

    def forecast_controlled(self, hist, horizon, control):
        return self._fc(hist, horizon, control)


def test_each_past_origin_is_given_covariates_only_up_to_that_origin():
    n = 400
    x = 100 + np.cumsum(np.random.default_rng(5).normal(0, 1.0, n))
    control = Control(past={"p": np.arange(n, dtype=float)}, future={"p": np.arange(n + HORIZON, dtype=float)})
    engine = _RecordingEngine()
    out = cal.calibrate(x, HORIZON, engine=engine, control=control, n_origins=12)
    assert out["origins"] >= cal.MIN_ORIGINS
    assert len(engine.calls) > out["origins"], "each origin and the final forecast go through the controlled path"
    for call in engine.calls:
        assert call["past"] == call["history"], f"past covariates must end at the origin: {call}"
        assert call["future"] == call["history"] + HORIZON, f"future covariates must end at origin plus horizon: {call}"
