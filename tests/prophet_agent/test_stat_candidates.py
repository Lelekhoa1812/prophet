"""Holt-Winters and ARIMA as combination candidates (owner request 2026-12-13; off until a measurement earns them in)."""
import numpy as np
import pytest

from prophet_agent.forecast import candidates as cd
from prophet_agent.forecast import ensemble as en


def _series(n=150, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    return 100 + 0.5 * t + 8 * np.sin(2 * np.pi * t / 12) + rng.normal(0, 1.5, n)


def test_the_models_are_off_until_measured():
    assert cd.STAT_MODELS is False
    names = [c.name for c in cd.build(_series(), [], domain="other", place=None)[0]]
    assert "holt_winters" not in names and "arima" not in names


def test_the_candidates_forecast_quantiles_and_follow_a_trend_and_a_season():
    y = _series()
    n = len(y)
    for cand in cd.stat_candidates(y, log=False, season=12):
        q = cand.predict(n - 12, 12)
        assert q.shape == (12, 9) and np.isfinite(q).all()
        assert np.all(np.diff(q, axis=1) >= 0)
        # the centre tracks the next year (trend 0.5 a step, a season of amplitude 8) to within a few standard errors
        assert np.mean(np.abs(q[:, 4] - y[n - 12:])) < 6.0
        # and beats the last value held
        assert np.mean(np.abs(q[:, 4] - y[n - 12:])) < np.mean(np.abs(y[n - 13] - y[n - 12:]))


def test_a_fit_reads_only_values_before_the_origin():
    y = _series()
    shifted = y.copy()
    shifted[100:] += 1000.0            # a break after the origin must not move a forecast made at 100
    for fn in (cd.ets_path, cd.arima_path):
        a = fn(y, 100, 6, log=False, season=12)
        b = fn(shifted, 100, 6, log=False, season=12)
        assert np.allclose(a, b)


def test_a_short_series_and_a_level_below_zero_are_refused_not_guessed():
    with pytest.raises(ValueError):
        cd.ets_path(np.arange(20.0), 20, 4, log=False, season=None)
    with pytest.raises(ValueError):
        cd.arima_path(np.linspace(-5, 5, 80), 80, 4, log=True, season=None)


def test_the_log_path_is_positive():
    y = np.exp(np.linspace(3, 4, 100) + np.random.default_rng(2).normal(0, 0.02, 100))
    for fn in (cd.ets_path, cd.arima_path):
        assert (fn(y, 100, 6, log=True, season=None) > 0).all()


def test_the_combination_scores_them_with_the_rules(monkeypatch):
    y = _series()
    monkeypatch.setattr(cd, "STAT_MODELS", True)
    cands, _notes, _rel = cd.build(y, [], domain="other", place=None, season=12)
    assert {"holt_winters", "arima", "naive"} <= {c.name for c in cands}
    res = en.run(y, 6, cands, n_origins=12, min_train=60)
    weights = {w["name"]: w["weight"] for w in res["weights"]}
    assert set(weights) >= {"holt_winters", "arima"}
    assert abs(sum(weights.values()) - 1.0) < 0.01


def test_a_fit_that_leaves_every_change_the_series_has_made_is_refused():
    x = np.cumsum(np.random.default_rng(3).normal(0, 1, 120))
    with pytest.raises(ValueError):
        cd._inside_envelope(np.full(12, x[-1] + 1000.0), x, 12)
    assert (cd._inside_envelope(np.full(12, x[-1] + 1.0), x, 12) == x[-1] + 1.0).all()


def test_a_spike_then_a_fit_does_not_blow_up_the_combination_score():
    # unemployment-like: flat near 5, one spike to 14.8 and a fall, as in 2020 (FRED UNRATE origin 868 exploded without the guard)
    rng = np.random.default_rng(4)
    y = np.concatenate([5 + np.cumsum(rng.normal(0, 0.05, 200)), np.linspace(5, 14.8, 3), np.linspace(13, 6, 10),
                        6 - np.cumsum(np.abs(rng.normal(0, 0.05, 30)))])
    for fn in (cd.ets_path, cd.arima_path):
        for t in range(len(y) - 30, len(y) - 8, 3):
            try:
                p = fn(y, t, 12, log=False, season=None)
            except ValueError:
                continue
            assert np.max(np.abs(p - y[t - 1])) <= cd.ENVELOPE * np.max(np.abs(y[12:t] - y[:t - 12])) + 1e-6
