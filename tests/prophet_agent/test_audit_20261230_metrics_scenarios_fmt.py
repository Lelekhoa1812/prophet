"""Audit 2026-12-30, three items: coverage with a missing band, the value_pct hint in the nested-shift refusal, and fmt
showing a small non-zero value as zero. Written before the fixes (strict TDD)."""
from __future__ import annotations

import numpy as np
import pytest

from prophet_agent.artifacts import report_content as rc
from prophet_agent.forecast import metrics
from prophet_agent.forecast import scenarios as sc

BAND = np.array([8.0, 9.0, 9.5, 10.0, 10.5, 11.0, 11.5, 12.0, 13.0])


# -- item 1: a missing forecast must not look like a hit or a miss --------------------------------------------------------

def test_coverage_of_an_observed_actual_with_a_missing_band_is_nan_not_a_miss():
    actual = np.array([[10.0, 12.0, 11.0]])
    q = np.tile(BAND, (1, 3, 1)).astype(float)
    q[0, 1, :] = np.nan                       # the band for the middle, observed, actual is missing
    assert np.isnan(metrics.coverage(actual, q))


def test_coverage_still_leaves_out_a_missing_actual():
    actual = np.array([[10.0, np.nan, 11.0]])
    q = np.tile(BAND, (1, 3, 1)).astype(float)
    assert metrics.coverage(actual, q) == pytest.approx(1.0)


def test_a_missing_forecast_at_an_observed_actual_leaves_the_score_nan_so_it_cannot_win():
    actual = np.array([[10.0, 12.0, 11.0]])
    pred = np.array([[10.0, np.nan, 11.0]])
    assert not np.isfinite(metrics.wape(actual, pred))
    assert not np.isfinite(metrics.bias(actual, pred))
    q = np.tile(BAND, (1, 3, 1)).astype(float)
    q[0, 1, :] = np.nan
    assert not np.isfinite(metrics.pinball(actual, q))


# -- item 2: the nested value_pct refusal must say which reading it used and offer the other ---------------------------

def test_a_value_pct_fraction_refusal_names_the_other_reading_too():
    s = [{"name": "us_recession", "probability": 0.1, "start": 2, "why": "a recession",
          "shift": {"kind": "level", "value_pct": 0.5}}]
    with pytest.raises(ValueError) as err:
        sc.validate(s, 24, None, [8019.0] * 24)
    msg = str(err.value)
    assert "shift_pct 50" in msg                       # the fraction reading, as the fix already gives it
    assert "0.5 per cent" in msg                       # and the per-cent reading is offered, not hidden


# -- item 3: fmt must not print a non-zero value as zero -------------------------------------------------------------

def test_fmt_shows_a_tiny_positive_value_as_a_bound_not_zero():
    assert rc.fmt(0.0004) == "0.00040"
    assert rc.fmt(0.0004, 3) == "0.00040"


def test_fmt_shows_a_tiny_negative_value_as_a_bound_not_zero():
    assert rc.fmt(-0.0004) == "-0.00040"
    assert rc.fmt(-0.02, 1) == "-0.020"
    assert rc.fmt(0.0, 3) == "0.000"


def test_fmt_keeps_exact_zero_and_ordinary_values():
    assert rc.fmt(0.0) == "0.000"
    assert rc.fmt(0.5) == "0.500"
    assert rc.fmt(0.0006) == "0.001"
    assert rc.fmt(12.34) == "12.34"
    assert rc.fmt(1234.5) == "1,234"


def test_a_figure_below_the_digit_cap_still_does_not_print_as_zero():
    assert float(rc.fmt(1e-20)) != 0
