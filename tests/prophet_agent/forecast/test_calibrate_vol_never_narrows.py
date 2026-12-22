"""The volatility-aware band never narrows a step below the raw band it repairs.

Defect (audit, calibrate.py vol_band): the volatility method's scales are fitted without a floor of 1, and its half-width is
sigma * sqrt(step), which need not reach the raw half-width at a short step. A volatility band could therefore sit inside the
raw band at step 1 (22 percent narrower in the reproduction; 9 of 300 random series).
"""
from statistics import NormalDist

import numpy as np

from prophet_agent.forecast import calibrate as cal
from prophet_agent.forecast.types import Forecast

_Z = np.array([NormalDist().inv_cdf(level) for level in cal.LEVELS])
_TOL = 1e-4   # the calibrated and raw bands are both rounded to four places in the result


class _NaiveStub:
    """A stand-in engine, not TimesFM: the centre is the last value, and the raw band is proportional to the spread of the
    recent one-step changes, widened with the horizon. Deliberately too narrow on a regime-switching series, so the calibration
    has something to repair."""

    def _fc(self, hist, horizon):
        hist = np.asarray(hist, dtype=float)
        sd = max(float(np.std(np.diff(hist[-60:]))), 1e-9)
        med = np.full(horizon, hist[-1])
        steps = np.arange(1, horizon + 1) ** 0.287
        q = med[:, None] + _Z[None, :] * 1.122 * sd * steps[:, None]
        return Forecast(med.copy(), q)

    def forecast(self, hist, horizon):
        return self._fc(hist, horizon)

    def forecast_controlled(self, hist, horizon, control):
        return self._fc(hist, horizon)


def _regime_series(seed, n=201):
    """A random walk whose volatility steps up late in the series (the case the volatility method exists for)."""
    rng = np.random.default_rng(seed)
    sig = np.where(np.arange(n) < n * 0.816, 1.0, 1.77)
    return 100 + np.cumsum(rng.normal(0, 1, n) * sig - 0.103)


def test_vol_band_is_never_narrower_than_the_raw_band_at_any_step_or_level():
    # Scales well below 1 would narrow a step; the floor is the raw band itself, so no level of any step may move inward.
    rng = np.random.default_rng(7)
    for _ in range(50):
        h = int(rng.integers(3, 12))
        last = float(rng.normal(100, 5))
        spread = rng.uniform(0.5, 3.0, size=h)[:, None]
        q = last + _Z[None, :] * spread * np.arange(1, h + 1)[:, None] ** 0.5
        scales = [float(v) for v in rng.uniform(0.05, 1.5, size=3)]
        sigma = float(rng.uniform(0.05, 2.0))
        out = cal.vol_band(q, sigma, scales)
        assert np.all(out[:, cal.Q_LO] <= q[:, cal.Q_LO] + 1e-12)
        assert np.all(out[:, cal.Q_HI] >= q[:, cal.Q_HI] - 1e-12)
        assert np.all(out[:, :cal.Q_MID] <= q[:, :cal.Q_MID] + 1e-12), "a lower level never moves up"
        assert np.all(out[:, cal.Q_MID + 1:] >= q[:, cal.Q_MID + 1:] - 1e-12), "an upper level never moves down"


def test_calibrated_band_is_never_narrower_than_raw_at_any_step_over_200_random_series():
    narrowed, volatility_seeds = [], 0
    for seed in range(200):
        x = _regime_series(seed)
        out = cal.calibrate(x, 6, engine=_NaiveStub(), n_origins=13)
        volatility_seeds += out["method"] == "ewma_volatility"
        raw_q10, raw_q90 = np.array(out["raw"]["q10"]), np.array(out["raw"]["q90"])
        cal_q10, cal_q90 = np.array(out["calibrated"]["q10"]), np.array(out["calibrated"]["q90"])
        steps = np.flatnonzero((cal_q10 > raw_q10 + _TOL) | (cal_q90 < raw_q90 - _TOL))
        if steps.size:
            narrowed.append((seed, out["method"], (steps + 1).tolist()))
    assert volatility_seeds > 0, "the volatility method must be exercised by this sample, or the check proves nothing"
    assert narrowed == [], f"calibrated band narrower than raw (seed, method, steps): {narrowed[:5]}"
