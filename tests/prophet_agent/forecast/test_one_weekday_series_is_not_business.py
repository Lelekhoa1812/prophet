"""A weekly series whose dates all fall on one weekday is weekly, not business-daily.

Defect (audit, season.py _kind_from_dates, health.py business_day_calendar): every date on a weekday read as business days, so a
weekly series with all dates on one weekday was a 5-step week with a season of 1 instead of 52. Business-daily is concluded only
when consecutive dates are one day apart; holidays must still leave business-daily recognised.
"""
from datetime import date, timedelta

import numpy as np

from prophet_agent.forecast.health import business_day_calendar
from prophet_agent.forecast.season import _kind_from_dates, choose_season


def _weekly_dates_on(weekday, n, start=date(2019, 1, 7)):
    """n dates seven days apart, all on one weekday (Monday = 0)."""
    first = start + timedelta(days=(weekday - start.weekday()) % 7)
    return [(first + timedelta(days=7 * i)).isoformat() for i in range(n)]


def _weekly_cycle(n, period=52, seed=0):
    t = np.arange(n)
    return 100 + 12 * np.sin(2 * np.pi * t / period) + np.random.default_rng(seed).normal(0, 1.0, n)


def _business_dates(n, holidays=()):
    days = np.busday_offset("2019-01-07", np.arange(n + len(holidays) + 10), roll="forward")
    keep = [str(d) for i, d in enumerate(days) if i not in set(holidays)]
    return keep[:n]


def test_weekly_dates_all_on_one_weekday_are_not_business_days_in_the_season_reader():
    for weekday in range(5):
        dates = _weekly_dates_on(weekday, 60)
        assert _kind_from_dates(dates) == "weekly", f"weekday {weekday}: one date a week is a weekly series"


def test_a_weekly_series_on_one_weekday_gets_its_52_week_season_not_a_business_season_of_one():
    n = 52 * 6
    x = _weekly_cycle(n)
    out = choose_season(x, dates=np.array(_weekly_dates_on(0, n), dtype=object))
    assert out["kind"] == "weekly", out
    assert out["season"] == 52, out


def test_weekly_dates_on_one_weekday_are_not_a_business_day_calendar():
    assert business_day_calendar(_weekly_dates_on(0, 52)) is None
    assert business_day_calendar(_weekly_dates_on(4, 52)) is None


def test_real_business_days_are_still_a_business_day_calendar_with_and_without_holidays():
    plain = _business_dates(120)
    assert business_day_calendar(plain) == {"calendar": "business_day", "weekly_cycle_steps": 5,
                                            "note": "weekend days are absent: one week is 5 steps of this series"}
    with_holidays = _business_dates(120, holidays=(15, 47, 88))
    assert business_day_calendar(with_holidays) is not None, "holidays leave a business-day calendar in place"
    assert _kind_from_dates(np.array(with_holidays, dtype=object)) == "business"
    assert _kind_from_dates(np.array(plain, dtype=object)) == "business"
