"""Audit item 1: the backtest row named "timesfm" carries a label saying what it scores.

For intermittent demand the "timesfm" row is the delivered object, TSB's expected volume (commit fa731efe, A6-01), and
TimesFM's own median is the separate "timesfm_median" row. That choice is deliberate and tested elsewhere
(test_r3_backtest_intermittent.py), so these tests only check that each row says what it is.
"""
from __future__ import annotations

import numpy as np

from prophet_agent.forecast import rolling as R
from prophet_agent.forecast.types import Forecast

HORIZON = 4


class _Narrow:
    """Stub engine: a near-zero median with a tight band, as TimesFM gives on lumpy demand."""

    def forecast_batch(self, contexts, horizon):
        point = np.zeros((len(contexts), horizon))
        q = np.repeat(np.linspace(-0.5, 0.5, 9)[None, None, :], len(contexts), axis=0)
        return Forecast(point, np.repeat(q, horizon, axis=1))


def _lumpy(n=200, seed=21):
    rng = np.random.default_rng(seed)
    return np.where(rng.random(n) < 0.2, rng.lognormal(np.log(10.0), 0.3, n), 0.0)


def _continuous(n=200, seed=5):
    rng = np.random.default_rng(seed)
    return 50.0 + 0.2 * np.arange(n) + rng.normal(0, 2.0, n)


def test_lumpy_timesfm_row_says_it_is_the_tsb_expected_volume():
    out = R.rolling_backtest(_lumpy(), HORIZON, n_origins=10, season=1, engine=_Narrow())
    basis = out["models"]["timesfm"]["basis"]
    assert "TSB" in basis and "expected volume" in basis
    assert "not TimesFM's median" in basis


def test_lumpy_median_row_says_it_is_timesfm_median():
    out = R.rolling_backtest(_lumpy(), HORIZON, n_origins=10, season=1, engine=_Narrow())
    assert out["models"]["timesfm_median"]["basis"].startswith("TimesFM median")


def test_continuous_timesfm_row_says_it_is_the_timesfm_median():
    out = R.rolling_backtest(_continuous(), HORIZON, n_origins=10, season=1, engine=_Narrow())
    assert out["models"]["timesfm"]["basis"] == "TimesFM median, scored with TimesFM's quantile band"
    assert "timesfm_median" not in out["models"]
