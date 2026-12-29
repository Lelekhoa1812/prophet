"""Two values on one date are never added together unless the caller says so (owner, 30 December 2026).

Summing is right for demand or sales and wrong for prices and rates, so the helper asks for agg instead of guessing.
"""
from __future__ import annotations

import pandas as pd
import pytest

from prophet_agent.sandbox import prophet_lib as pl


def _quotes() -> pd.Series:
    days = list(pd.date_range("2026-01-01", periods=10, freq="D"))
    idx = pd.DatetimeIndex(days + [days[4]])
    return pd.Series([7400.0] * 10 + [7410.0], index=idx)


def test_a_series_with_two_values_on_one_date_needs_agg():
    with pytest.raises(ValueError, match="agg="):
        pl.prepare_series(_quotes(), freq="D")


def test_a_table_with_two_values_on_one_date_needs_agg():
    q = _quotes()
    df = pd.DataFrame({"date": q.index, "close": q.values})
    with pytest.raises(ValueError, match="agg="):
        pl.prepare_series(df, value="close", time="date", freq="D")


@pytest.mark.parametrize("agg,expected", [("mean", 7405.0), ("sum", 14810.0), ("last", 7410.0)])
def test_the_named_method_is_applied(agg, expected):
    s, rep = pl.prepare_series(_quotes(), freq="D", agg=agg)
    assert s.loc["2026-01-05"] == expected
    assert any(agg in n for n in rep["notes"])


def test_build_series_that_would_sum_them_needs_agg_too():
    q = _quotes()
    df = pd.DataFrame({"date": q.index.strftime("%Y-%m-%d"), "close": q.values})
    with pytest.raises(ValueError, match="agg="):
        pl.build_series(df, value="close", time="date", freq="D")


def test_build_series_without_a_step_adds_nothing_so_needs_no_method():
    q = _quotes()
    df = pd.DataFrame({"date": q.index.strftime("%Y-%m-%d"), "close": q.values})
    assert len(pl.build_series(df, value="close", time="date")) == 11


def test_rows_on_different_days_still_add_up_into_a_month():
    days = pd.date_range("2026-01-01", "2026-03-31", freq="D")
    s, _ = pl.prepare_series(pd.Series(1.0, index=days), freq="MS")
    assert list(s) == [31.0, 28.0, 31.0]


def _long_table() -> pd.DataFrame:
    days = pd.date_range("2026-01-01", periods=6, freq="D")
    rows = [{"city": c, "date": d, "v": 1.0} for c in ("a", "b") for d in days]
    rows.append({"city": "b", "date": days[2], "v": 3.0})
    return pd.DataFrame(rows)


def test_panel_names_the_entity_that_needs_a_method():
    with pytest.raises(ValueError, match=r"city 'b'.*agg="):
        pl.panel(_long_table(), "city", "date", "v", freq="D")


def test_panel_passes_the_method_on():
    series, _ = pl.panel(_long_table(), "city", "date", "v", freq="D", agg="mean")
    assert series["b"].iloc[2] == 2.0


def test_the_playbooks_and_scan_recipe_say_how_to_name_the_method():
    from pathlib import Path
    skills = Path(pl.__file__).resolve().parents[1] / "skills"
    for name in ("missing_data.md", "profile_data.md"):
        assert "share a date" in (skills / name).read_text(), name
    assert "share a date" in (Path(pl.__file__).with_name("prophet_scan.py")).read_text()
