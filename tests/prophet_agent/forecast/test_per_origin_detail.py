"""The rolling backtest reports each window (origin) on its own, not only the totals.

The per-origin rows are the same measure as the totals they sit beside: their mean MASE equals the model's MASE, their
wins equal the wins count, and their 80 percent coverage averages to the model's coverage. Nothing here is a measurement
of TimesFM: the engines are fakes that forecast from the known future, as in test_equal_blend.py."""
from __future__ import annotations

import numpy as np
import pytest

from prophet_agent.forecast import rolling as R
from prophet_agent.forecast.types import Forecast


class _FakeEngine:
    """'mirror' misses every window by 10 in the other direction; 'perfect' is exact."""

    def __init__(self, x, mode):
        self.x, self.mode = np.asarray(x, dtype=float), mode

    def forecast_batch(self, contexts, horizon):
        pts = []
        for ctx in contexts:
            y = self.x[len(ctx):len(ctx) + horizon]
            pts.append({"mirror": 2 * y - 100, "perfect": y.copy()}[self.mode])
        point = np.stack(pts)
        return Forecast(point, np.repeat(point[..., None], 9, axis=-1))


def _alternating(n=60):
    return np.where(np.arange(n) % 2 == 0, 90.0, 110.0)


def test_each_window_is_reported_with_its_origin_and_scores():
    x = _alternating()
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_FakeEngine(x, "mirror"), control=None)
    rows = out["per_origin"]
    assert len(rows) == out["origins"] == 6
    assert [r["origin"] for r in rows] == sorted(r["origin"] for r in rows)       # oldest first
    assert rows[-1]["window_end"] == len(x) - 1                                  # the last window ends at the last point
    for r in rows:
        assert set(r) >= {"origin", "window_end", "timesfm_mase", "best_baseline_mase", "timesfm_wins", "coverage_80"}


def test_the_rows_agree_with_the_totals_they_sit_beside():
    x = _alternating()
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_FakeEngine(x, "mirror"), control=None)
    rows = out["per_origin"]
    mase = [r["timesfm_mase"] for r in rows if r["timesfm_mase"] is not None]
    assert np.mean(mase) == pytest.approx(out["models"]["timesfm"]["mase"], abs=1e-3)
    assert sum(1 for r in rows if r["timesfm_wins"]) == out["wins_vs_best_baseline"]
    cov = [r["coverage_80"] for r in rows if r["coverage_80"] is not None]
    assert np.mean(cov) == pytest.approx(out["timesfm_range_coverage_80"], abs=1e-3)


def test_a_perfect_engine_wins_every_window_it_can_be_compared_on():
    x = _alternating()
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_FakeEngine(x, "perfect"), control=None)
    rows = out["per_origin"]
    assert all(r["timesfm_mase"] == pytest.approx(0.0) for r in rows)
    assert all(r["timesfm_wins"] for r in rows)
    assert all(r["best_baseline_mase"] is None or r["best_baseline_mase"] > 0 for r in rows)


def test_lumpy_demand_rows_still_agree_with_the_totals():
    """Intermittent demand adds a timesfm_median entry; the window rows must keep the same TimesFM measure as the totals."""
    x = np.array([0.0, 0.0, 5.0, 0.0, 0.0, 7.0] * 10)
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_FakeEngine(x, "mirror"), control=None)
    assert "timesfm_median" in out["models"], "the series should be treated as lumpy for this test to mean anything"
    rows = out["per_origin"]
    assert sum(1 for r in rows if r["timesfm_wins"]) == out["wins_vs_best_baseline"]
    mase = [r["timesfm_mase"] for r in rows if r["timesfm_mase"] is not None]
    assert np.mean(mase) == pytest.approx(out["models"]["timesfm"]["mase"], abs=1e-3)
