"""The band drift rule: do later actuals fall outside a forecast's 10 to 90 percent band more or less often than 20 percent?

The numbers are exact binomial tails, worked out by hand for the cases below. Nothing here measures a model."""
from __future__ import annotations

import math

import pytest

from prophet_agent.forecast.drift import MIN_STEPS, band_drift, binom_tail


def test_the_binomial_tail_matches_a_hand_worked_value():
    # Bin(10, 0.2): P(X >= 4) = 1 - (P0 + P1 + P2 + P3) = 1 - 0.879126 = 0.120874
    assert binom_tail(4, 10, 0.2) == pytest.approx(0.120874, abs=1e-6)
    assert binom_tail(0, 10, 0.2) == pytest.approx(1.0)


def test_a_band_that_leaves_about_a_fifth_outside_is_in_band():
    actual = [5.0] * 8 + [0.0, 0.0]                          # 2 of 10 outside
    q10 = [4.0] * 10
    q90 = [6.0] * 10
    out = band_drift(actual[:10], q10, q90)
    assert out["breaches"] == 2 and out["matured"] == 10
    assert out["verdict"] == "in_band"


def test_too_many_breaches_says_the_band_is_too_narrow():
    # 20 steps, 9 outside: P(X >= 9) for Bin(20, 0.2) is about 0.010, below 0.05
    actual = [10.0] * 9 + [5.0] * 11
    out = band_drift(actual, [4.0] * 20, [6.0] * 20)
    assert out["breaches"] == 9 and out["above"] == 9 and out["below"] == 0
    assert out["verdict"] == "too_narrow"
    assert out["p_value"] < 0.05


def test_no_breaches_over_many_steps_says_the_band_is_too_wide():
    # 20 steps, none outside: P(X <= 0) = 0.8**20 = 0.0115, two sided 0.023, below 0.05
    actual = [5.0] * 20
    out = band_drift(actual, [4.0] * 20, [6.0] * 20)
    assert out["breaches"] == 0 and out["verdict"] == "too_wide"


def test_too_few_matured_steps_is_too_early_whatever_they_show():
    n = MIN_STEPS - 1
    out = band_drift([10.0] * n, [4.0] * n, [6.0] * n)
    assert out["verdict"] == "too_early" and out["matured"] == n


def test_steps_with_no_actual_yet_are_not_counted():
    actual = [5.0] * 12 + [None] * 8
    out = band_drift(actual, [4.0] * 20, [6.0] * 20)
    assert out["matured"] == 12 and out["horizon"] == 20


def test_a_reversed_or_missing_band_is_refused_not_scored():
    with pytest.raises(ValueError):
        band_drift([5.0] * 10, [6.0] * 10, [4.0] * 10)
    with pytest.raises(ValueError):
        band_drift([5.0] * 10, [4.0] * 9, [6.0] * 10)


def test_the_reading_names_the_direction_in_plain_words():
    out = band_drift([10.0] * 9 + [5.0] * 11, [4.0] * 20, [6.0] * 20)
    assert "outside" in out["reading"] and "20%" in out["reading"]
    assert math.isfinite(out["p_value"])


def test_a_forecast_with_no_steps_says_so_rather_than_no_band():
    from prophet_agent.forecast.drift import checkability
    ok, why = checkability({"point": [], "quantiles": {"0.1": [], "0.9": []}})
    assert ok is False and "no forecast steps to check" in why


def test_a_tie_between_above_and_below_is_not_read_as_mostly_one_side():
    # 40 steps, 10 above and 10 below the band: the breaches split evenly, so no side is named.
    act = [2.0] * 10 + [-1.0] * 10 + [0.5] * 20
    r = band_drift(act, [0.0] * 40, [1.0] * 40)
    assert r["verdict"] == "too_narrow"
    assert r["above"] == r["below"] == 10
    assert "mostly" not in r["reading"]
    assert "split evenly" in r["reading"]
