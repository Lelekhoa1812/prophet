"""A month still running, labelled by its first day, is marked unfinished when it was built from finer rows (31 December 2026).

Motivation: daily rows through 15 December aggregated by month start give a "2026-12-01" point that looks like a publisher's
finished monthly figure. The difference is known only where the rows are aggregated, so it is saved with the series. A monthly
series read from a publisher carries nothing and is not marked.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from prophet_agent.sandbox import prophet_lib as pl
from prophet_agent.tools.timesfm_tool import _last_observed


def daily(last="2026-12-15", start="2026-09-01"):
    idx = pd.date_range(start, last, freq="D")
    return pd.DataFrame({"date": idx.strftime("%Y-%m-%d"), "v": [1.0] * len(idx)})


WANT = {"label": "2026-12-01", "ends": "2026-12-31", "observed_through": "2026-12-15"}


@pytest.mark.parametrize("agg", ["mean", "last", "sum"])
def test_a_month_built_from_daily_rows_records_how_far_it_got(agg):
    s = pl.build_series(daily(), value="v", time="date", freq="MS", agg=agg)
    assert s.attrs.get("open_period") == WANT, s.attrs


def test_prepare_series_records_it_too():
    s, _ = pl.prepare_series(daily(), value="v", time="date", freq="MS", agg="mean")
    assert s.attrs.get("open_period") == WANT, s.attrs


def test_a_publishers_monthly_figures_carry_nothing():
    months = pd.DataFrame({"date": ["2026-10-01", "2026-11-01", "2026-12-01"], "v": [1.0, 2.0, 3.0]})
    assert "open_period" not in pl.build_series(months, value="v", time="date", freq="MS", agg="mean").attrs
    panel = pd.concat([months, months])          # several rows on one date are not finer data
    assert "open_period" not in pl.build_series(panel, value="v", time="date", freq="MS", agg="sum").attrs


def test_a_month_end_grid_is_left_to_the_label_rule():
    assert "open_period" not in pl.build_series(daily(), value="v", time="date", freq="ME", agg="mean").attrs


def test_it_is_saved_with_the_series_and_read_back(tmp_path, monkeypatch):
    import json
    monkeypatch.chdir(tmp_path)
    s = pl.build_series(daily(), value="v", time="date", freq="MS", agg="mean")
    pl.save_series(s, "out/series.json", name="v")
    assert json.loads((tmp_path / "out/series.json").read_text())["open_period"] == {"v": WANT}
    pl.save_series(s.iloc[:-1], "out/cut.json", name="v")        # the open month was dropped: nothing to say
    assert "open_period" not in json.loads((tmp_path / "out/cut.json").read_text())


@pytest.mark.parametrize("today,unfinished", [(date(2026, 12, 31), True), (date(2027, 1, 5), False)])
def test_the_forecast_record_marks_it_only_while_the_month_runs(today, unfinished):
    out = _last_observed([1.0, 2.0], ["2026-11-01", "2026-12-01"], today=today, open_period=WANT)
    assert bool(out.get("period_unfinished")) is unfinished, out
    if unfinished:
        assert "2026-12-15" in out["note"]


def test_a_record_for_another_label_is_ignored():
    out = _last_observed([1.0, 2.0], ["2026-10-01", "2026-11-01"], today=date(2026, 12, 31), open_period=WANT)
    assert not out.get("period_unfinished")


# Review, 31 December: two release days in a month (two publishers, or a mid-month revision) are not finer data.
@pytest.mark.parametrize("agg", ["mean", "last"])
def test_two_release_days_in_a_month_are_not_finer_data(agg):
    stamps = [f"2026-{m:02d}-{d:02d}" for m in (9, 10, 11, 12) for d in (1, 15)]
    df = pd.DataFrame({"date": stamps, "v": [1.0] * len(stamps)})
    assert "open_period" not in pl.build_series(df, value="v", time="date", freq="MS", agg=agg).attrs


def test_weekly_rows_are_finer_than_a_month_and_monthly_rows_than_a_quarter():
    weeks = pd.date_range("2026-09-07", "2026-12-14", freq="W-MON")
    df = pd.DataFrame({"date": weeks.strftime("%Y-%m-%d"), "v": [1.0] * len(weeks)})
    got = pl.build_series(df, value="v", time="date", freq="MS", agg="mean").attrs["open_period"]
    assert got["observed_through"] == "2026-12-14"
    months = pd.DataFrame({"date": [f"2026-{m:02d}-01" for m in range(1, 12)], "v": [1.0] * 11})
    got = pl.build_series(months, value="v", time="date", freq="QS", agg="mean").attrs["open_period"]
    assert got == {"label": "2026-10-01", "ends": "2026-12-31", "observed_through": "2026-11-01"}
