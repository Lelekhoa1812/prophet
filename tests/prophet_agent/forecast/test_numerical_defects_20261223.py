"""Numerical defects in the forecasting code, one test per defect (2026-12-23 audit batch).

Each test is synthetic and seeded. None loads the real TimesFM weights: the TimesFM point test uses a fake model.
"""
from __future__ import annotations

import numpy as np
import pytest

from prophet_agent.forecast import baselines, metrics, timesfm, tsb
from prophet_agent.forecast.backtest import BacktestData, run_backtest
from prophet_agent.forecast.demand_domain import is_count_demand
from prophet_agent.forecast.tsb import expected_volume, tsb_band
from prophet_agent.forecast.types import Forecast


# ---------------------------------------------------------------- 1. one count predicate for every baseline band

def _poisson_counts_with_one_refund(seed: int = 4, n: int = 200) -> np.ndarray:
    s = np.random.default_rng(seed).poisson(1.2, n).astype(float)
    s[37] = -1.0                      # one refund day among 200 counts
    return s


def test_one_refund_day_in_a_count_history_does_not_make_a_baseline_band_negative():
    s = _poisson_counts_with_one_refund()
    _, q_ma = baselines.moving_average(s, 4, 8)
    _, q_sn = baselines.seasonal_naive(s, 4, 7)
    _, q_sy = baselines.seasonal_year(s, 4, 7)
    assert (q_ma >= 0).all() and (q_sn >= 0).all() and (q_sy >= 0).all()


def test_the_count_rules_share_one_predicate_with_timesfm_tolerance():
    s = _poisson_counts_with_one_refund()
    assert is_count_demand(s) is True
    assert timesfm.nonnegative_domain(s) is True
    assert baselines._nonneg(s) is True
    # tsb.is_intermittent sees the refund as a period with no sale: the same series with the refund set to zero
    # must classify the same way, so the refund does not change the demand class.
    zeroed = s.copy()
    zeroed[37] = 0.0
    assert tsb.is_intermittent(s) == tsb.is_intermittent(zeroed)


def test_a_history_with_more_than_two_percent_below_zero_is_not_count_demand_anywhere():
    s = np.random.default_rng(5).poisson(1.2, 100).astype(float)
    s[:3] = -1.0                      # 3 percent below zero, over the 2 percent tolerance
    assert is_count_demand(s) is False
    assert timesfm.nonnegative_domain(s) is False
    assert baselines._nonneg(s) is False
    assert tsb.is_intermittent(s) is False


# ---------------------------------------------------------------- 2. non-finite forecasts fail the model, never win

def _demand(seed: int = 0, n_series: int = 12, periods: int = 80) -> np.ndarray:
    # strictly positive, so every series is active at every origin
    return np.random.default_rng(seed).poisson(3.0, (n_series, periods)).astype(float) + 1.0


def _naive(origin):
    last = np.array([c[-1] for c in origin.contexts])
    return Forecast(np.repeat(last[:, None], origin.horizon, axis=1),
                    np.repeat(np.repeat(last[:, None], origin.horizon, axis=1)[..., None], 9, axis=-1))


def _mean8(origin):
    mean = np.array([c[-8:].mean() for c in origin.contexts])
    p = np.repeat(mean[:, None], origin.horizon, axis=1)
    return Forecast(p, np.repeat(p[..., None], 9, axis=-1))


def _broken(origin):
    p = np.full((len(origin.contexts), origin.horizon), np.nan)
    return Forecast(p, np.full((len(origin.contexts), origin.horizon, 9), np.nan))


def _broken_at_one_origin(origin):
    if origin.index % 2 == 0:
        return _broken(origin)
    return _naive(origin)


def _load(demand):
    return lambda: BacktestData(demand=demand)


def test_a_model_with_non_finite_forecasts_is_marked_failed_and_never_the_best_baseline():
    d = _demand()
    out = run_backtest(_load(d), {"timesfm": _mean8, "naive": _naive, "broken": _broken}, horizon=2, n_origins=6)
    assert out["models"]["broken"]["failed"] is True
    assert out["verdict"]["best_baseline"] == "naive"
    assert np.isfinite(out["verdict"]["best_baseline_head_wape"])


@pytest.mark.parametrize("order", [("broken", "naive"), ("naive", "broken")])
def test_the_best_baseline_does_not_depend_on_candidate_order(order):
    d = _demand()
    models = {"timesfm": _mean8, "naive": _naive, "broken": _broken}
    ordered = {k: models[k] for k in (*order, "timesfm")}
    out = run_backtest(_load(d), ordered, horizon=2, n_origins=6)
    ref = run_backtest(_load(d), {"timesfm": _mean8, "naive": _naive, "broken": _broken}, horizon=2, n_origins=6)
    assert out["verdict"]["best_baseline"] == ref["verdict"]["best_baseline"] == "naive"
    assert out["verdict"]["best_baseline_head_wape"] == ref["verdict"]["best_baseline_head_wape"]


def test_a_model_that_fails_at_one_origin_is_failed_as_a_whole():
    d = _demand()
    out = run_backtest(_load(d), {"timesfm": _mean8, "naive": _naive, "flaky": _broken_at_one_origin},
                       horizon=2, n_origins=6)
    assert out["models"]["flaky"]["failed"] is True
    assert out["verdict"]["best_baseline"] == "naive"


def test_a_failed_challenger_gives_no_measured_improvement():
    d = _demand()
    out = run_backtest(_load(d), {"timesfm": _broken, "naive": _naive}, horizon=2, n_origins=6)
    assert out["models"]["timesfm"]["failed"] is True
    assert out["verdict"]["challenger_failed"] is True
    assert out["verdict"]["improvement_vs_best_baseline"] is None
    assert out["verdict"]["improvement_vs_oracle"] is None


# ---------------------------------------------------------------- 3. a non-finite actual is excluded everywhere

def test_a_missing_actual_is_left_out_of_wape_bias_pinball_and_mase():
    a = np.array([[4.0, np.nan, 6.0]])
    p = np.array([[5.0, 9.0, 5.0]])
    q = np.repeat(p[..., None], 9, axis=-1)
    a_fin, p_fin = np.array([[4.0, 6.0]]), np.array([[5.0, 5.0]])
    q_fin = np.repeat(p_fin[..., None], 9, axis=-1)
    assert metrics.wape(a, p) == pytest.approx(metrics.wape(a_fin, p_fin)) == pytest.approx(0.2)
    assert metrics.bias(a, p) == pytest.approx(metrics.bias(a_fin, p_fin))
    assert metrics.pinball(a, q) == pytest.approx(metrics.pinball(a_fin, q_fin))
    scale = np.array([2.0])
    assert metrics.mase(a, p, scale) == pytest.approx(metrics.mase(a_fin, p_fin, scale))


def test_wis_of_a_missing_actual_is_nan_so_a_mean_can_skip_it():
    a = np.array([[4.0, np.nan]])
    q = np.repeat(np.array([[4.0, 5.0]])[..., None], 9, axis=-1)
    w = metrics.wis(a, q)
    assert np.isnan(w[0, 1]) and np.isfinite(w[0, 0])


def _scored_windows(d, horizon=2, n_origins=6, activity_window=26):
    """The scored origins, and the actual windows and naive last values at each, with the backtest's activity rule: a
    series is active when its last activity_window history points sum above zero (a NaN in that window makes it inactive)."""
    last_origin = d.shape[1] - horizon
    origins = list(range(max(8, last_origin - n_origins + 1), last_origin + 1))
    acts, lasts = [], []
    for o in origins:
        hist = d[:, :o]
        active = np.where(hist[:, -min(activity_window, o):].sum(axis=1) > 0)[0]
        acts.append(d[active, o:o + horizon])
        lasts.append(np.repeat(d[active, o - 1][:, None], horizon, axis=1))
    return origins, np.concatenate(acts, axis=0), np.concatenate(lasts, axis=0)


def test_backtest_drops_a_missing_actual_from_scores_and_calibration_and_reports_the_count():
    d = _demand()
    d[1, 74] = np.nan                  # inside the windows of origins 73 and 74
    d[2, 77] = np.nan                  # inside the windows of origins 76 and 77
    out = run_backtest(_load(d), {"naive": _naive, "mean8": _mean8}, horizon=2, n_origins=6)
    origins, acts, _ = _scored_windows(d)
    assert out["non_finite_actuals_dropped"] == int((~np.isfinite(acts)).sum()) == 4
    res = out["models"]["naive"]
    assert np.isfinite(res["all"]["wape"]) and np.isfinite(res["all"]["bias"])
    assert np.isfinite(res["all"]["pinball"]) and np.isfinite(res["head"]["wape"])
    assert np.isfinite(res["all"]["wis"]) and np.isfinite(res["head"]["wis"])
    assert all(np.isfinite(v) for v in res["by_horizon"])


def test_backtest_calibration_counts_only_finite_actuals():
    d = _demand(seed=3)
    d[0, 74] = np.nan
    out = run_backtest(_load(d), {"naive": _naive}, horizon=2, n_origins=6)
    _, acts, lasts = _scored_windows(d)
    fin = np.isfinite(acts)
    # the naive band is the last value at every quantile, so each calibration level is the same share
    expected = float(np.mean(acts[fin] <= lasts[fin]))
    cal = out["models"]["naive"]["calibration"]
    assert len(cal) == 9
    assert np.allclose(cal, expected), (cal, expected)


# ---------------------------------------------------------------- 4. the lab tsb baseline uses expected volume

def test_the_lab_tsb_baseline_point_is_the_expected_volume_not_the_median():
    from prophet_agent.forecast import lab
    hist = np.zeros(120)
    hist[::9] = 12.0                   # lumpy: sales on one period in nine
    fc = lab._baseline("tsb", hist, 4, None)
    assert np.allclose(fc.point, expected_volume(hist, 4))
    assert fc.point[0] > 0, "the sampler's median is zero for this demand; the point must not be the median"
    band = tsb_band(hist, 4)
    assert (fc.q[:, 0] <= fc.point + 1e-12).all() and (fc.q[:, 8] >= fc.point - 1e-12).all()
    assert np.allclose(fc.q, band)


# ---------------------------------------------------------------- 5. two adjacent spikes in a short series

def test_two_adjacent_spikes_in_a_series_shorter_than_28_points_are_both_flagged():
    from prophet_agent.sandbox import prophet_lib
    x = 10 + np.random.default_rng(2).normal(0, 0.5, 20)
    x[9] = 60.0
    x[10] = 60.0
    out = prophet_lib.detect_anomalies(x)
    assert {9, 10} <= set(out["indices"]), out["indices"]


def test_a_single_spike_in_a_short_series_is_still_flagged():
    from prophet_agent.sandbox import prophet_lib
    x = 10 + np.random.default_rng(2).normal(0, 0.5, 20)
    x[9] = 60.0
    assert 9 in prophet_lib.detect_anomalies(x)["indices"]


# ---------------------------------------------------------------- 6. moving-average 80 percent band coverage

def _sim_series(kind: str, rng: np.random.Generator, m: int) -> np.ndarray:
    if kind == "seasonal":
        return np.array([10.0, 14.0, 7.0, 12.0])[np.arange(m) % 4] + rng.normal(0.0, 2.0, m)
    return 50.0 + np.cumsum(rng.normal(0.0, 2.0, m))                # random walk


@pytest.mark.parametrize("kind", ["seasonal", "random_walk"])
@pytest.mark.parametrize("window", [4, 8])
def test_moving_average_80_percent_band_covers_close_to_its_nominal_level(kind, window):
    rng = np.random.default_rng(20261223)
    hits = []
    for _ in range(1500):
        full = _sim_series(kind, rng, 48 + 4)
        _, q = baselines.moving_average(full[:48], 4, window)
        hits.append(metrics.coverage(full[48:], q))
    cov = float(np.mean(hits))
    assert 0.78 <= cov <= 0.84, f"{kind} window {window}: measured coverage {cov:.3f}"


# ---------------------------------------------------------------- 7. TimesFM point is the sorted median

class _FakeOut:
    def __init__(self, forecast, quantiles):
        self.forecast = forecast
        self.quantiles = quantiles


class _FakeModel:
    """Stands in for the MLX model. Its point deliberately differs from its own median so the test can tell them apart."""
    global_context = 64

    def predict_batch(self, batch, horizon, return_quantiles):
        outs = []
        for x in batch:
            base = float(x[-1])
            levels = np.linspace(-2.0, 2.0, 9)
            q = np.stack([np.full(horizon, base + d) for d in levels], axis=-1)
            outs.append(_FakeOut(np.full(horizon, base + 0.7), q))
        return outs


def _engine():
    import threading
    eng = timesfm.TimesFMEngine.__new__(timesfm.TimesFMEngine)
    eng.model = _FakeModel()
    eng._infer_lock = threading.Lock()
    return eng


def test_timesfm_batch_point_is_the_sorted_median_not_the_model_point():
    eng = _engine()
    series = np.linspace(20.0, 30.0, 50)
    fc = eng.forecast(series, 3)
    assert np.allclose(fc.point, fc.q[:, 4])
    assert np.allclose(fc.point, 30.0)


def test_timesfm_controlled_point_is_the_sorted_median():
    from prophet_agent.forecast.control import Control

    def decode(self, tgt, po, pf, tmask, horizon):
        levels = np.linspace(-2.0, 2.0, 9)
        row = np.stack([np.full(horizon, 5.0 + d) for d in levels], axis=-1)
        return np.stack([row, row])     # (variates, horizon, quantiles); the first row is the target

    eng = _engine()
    eng._decode = decode.__get__(eng)
    fc = eng.forecast_controlled(np.linspace(1.0, 9.0, 40), 3, Control())
    assert np.allclose(fc.point, 5.0)
    assert np.allclose(fc.point, fc.q[:, 4])


# ---------------------------------------------------------------- 8. WIS, coverage by horizon, infinite residuals

def _perfect(demand_matrix):
    def predictor(origin):
        act = demand_matrix[origin.active, origin.index:origin.index + origin.horizon]
        return Forecast(act.copy(), np.repeat(act[..., None], 9, axis=-1))
    return predictor


def test_backtest_reports_wis_and_coverage_by_horizon():
    d = _demand(seed=9)
    out = run_backtest(_load(d), {"perfect": _perfect(d), "naive": _naive}, horizon=2, n_origins=6)
    perfect = out["models"]["perfect"]
    assert perfect["head"]["wis"] == pytest.approx(0.0, abs=1e-12)
    assert perfect["coverage_by_horizon"] == [1.0, 1.0]
    naive = out["models"]["naive"]
    assert naive["head"]["wis"] > 0 and len(naive["coverage_by_horizon"]) == 2
    assert all(0.0 <= c <= 1.0 for c in naive["coverage_by_horizon"])


def test_conformal_report_counts_infinite_residuals_as_dropped():
    from prophet_agent.sandbox import prophet_stats
    res = np.r_[np.linspace(-1.0, 1.0, 20), np.inf, -np.inf, np.nan]
    _, _, report = prophet_stats.conformal_interval(res, np.zeros(3), alpha=0.1)
    assert report["dropped_residuals"] == 3
    assert report["calibration_size"] == 20
