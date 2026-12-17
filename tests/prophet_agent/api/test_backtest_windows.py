"""The per-window rows of a stored backtest: one series, several series in a panel, and a result from before per-window
rows existed (which shows nothing rather than guessing)."""
from __future__ import annotations

from prophet_agent.api.backtest_windows import backtest_windows

ROW = {"origin": 56, "window_end": 59, "window_end_date": "2026-01-04", "timesfm_mase": 0.8, "best_baseline_mase": 1.1,
       "timesfm_wins": True, "coverage_80": 0.75}


def test_a_single_series_gives_its_windows_in_order():
    result = {"horizon": 4, "origins": 2, "per_origin": [ROW, {**ROW, "origin": 60, "window_end": 63, "timesfm_wins": False}],
              "wins_vs_best_baseline": 1, "best_baseline": "last_value", "timesfm_range_coverage_80": 0.75}
    out = backtest_windows(7, result)
    assert len(out) == 1
    series = out[0]
    assert series["step"] == 7 and series["series"] is None
    assert series["best_baseline"] == "last_value"
    assert [w["origin"] for w in series["windows"]] == [56, 60]
    assert series["wins"] == 1 and series["windows_total"] == 2


def test_a_panel_gives_one_block_per_series_and_skips_failed_ones():
    result = {"series": {"A": {"per_origin": [ROW], "best_baseline": "mean_last_season", "wins_vs_best_baseline": 1},
                         "B": {"error": "series too short"}}}
    out = backtest_windows(3, result)
    assert [s["series"] for s in out] == ["A"]
    assert out[0]["best_baseline"] == "mean_last_season"


def test_a_result_without_window_rows_shows_nothing():
    assert backtest_windows(1, {"horizon": 4, "models": {}}) == []
    assert backtest_windows(1, {}) == []


def test_non_finite_scores_stay_none():
    bad = {**ROW, "timesfm_mase": None, "timesfm_wins": None, "best_baseline_mase": None}
    out = backtest_windows(2, {"per_origin": [bad]})
    assert out[0]["windows"][0]["timesfm_mase"] is None
    assert out[0]["wins"] == 0 and out[0]["windows_total"] == 0
