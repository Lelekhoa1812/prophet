"""A data-quality profile of the history a forecast is made from, recorded before the forecast reads the numbers.

It warns; it does not refuse. Checks: a filled stretch at the end (identical values), repeated dates, dates out of order,
and missing periods between dates. Without dates, only the values can be checked, and the profile says so."""
from __future__ import annotations

import datetime as dt

from prophet_agent.forecast.data_quality import profile


def _days(n, start=0):
    import datetime as dt
    base = dt.date(2026, 1, 1)
    return [(base + dt.timedelta(days=start + i)).isoformat() for i in range(n)]


def test_a_clean_series_with_regular_dates_is_ok():
    out = profile([float(i % 7) for i in range(30)], _days(30))
    assert out["verdict"] == "ok" and out["issues"] == [] and out["dates"] == "checked"


def test_a_filled_stretch_at_the_end_is_flagged_with_its_length():
    x = [float(i) for i in range(20)] + [7.0] * 5
    out = profile(x, _days(25))
    assert out["verdict"] == "warnings"
    assert any("last 5 values are identical" in i for i in out["issues"])


def test_a_constant_series_at_its_floor_is_not_a_filled_stretch():
    out = profile([0.0] * 10 + [1.0, 2.0], _days(12))
    assert not any("identical" in i for i in out["issues"])


def test_repeated_dates_are_counted():
    d = _days(10)
    d.insert(5, d[4])
    out = profile([float(i) for i in range(11)], d)
    assert any("1 repeated date" in i for i in out["issues"])


def test_dates_out_of_order_are_counted():
    d = _days(10)
    d[3], d[4] = d[4], d[3]
    out = profile([float(i) for i in range(10)], d)
    assert any("out of order" in i for i in out["issues"])


def test_a_missing_period_between_dates_is_counted():
    d = _days(12)
    del d[6]                                  # one day gone from a daily series
    out = profile([float(i) for i in range(11)], d)
    assert any("1 period missing between dates" in i for i in out["issues"])


def test_without_dates_only_the_values_are_checked_and_that_is_said():
    out = profile([float(i) for i in range(15)], None)
    assert out["dates"] == "not given" and out["verdict"] == "ok"


def test_unreadable_dates_are_said_not_guessed():
    out = profile([1.0, 2.0, 3.0], ["not a date", "x", "y"])
    assert out["dates"] == "unreadable" and not any("missing" in i for i in out["issues"])


def _tool_stub():
    import numpy as np
    from prophet_agent.forecast.types import Forecast

    class _Stub:
        checkpoint = "stub-checkpoint"
        global_context = 16
        last_quantile_crossings = None

        def forecast_batch(self, series_list, horizon):
            n = len(series_list)
            point = np.stack([np.full(horizon, float(np.asarray(x)[-1])) for x in series_list])
            return Forecast(point, np.tile(np.linspace(0, 8, 9), (n, horizon, 1)))
    return _Stub()


def test_a_forecast_result_carries_the_profile_of_its_history(monkeypatch):
    from prophet_agent.forecast import timesfm as timesfm_mod
    from prophet_agent.tools.timesfm_tool import _run
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _tool_stub()))
    values = [float(i) for i in range(20)] + [25.0] * 4
    out = _run({"values": values, "horizon": 3}, "k-dq")
    assert out["data_quality"]["verdict"] == "warnings"
    assert any("last 4 values are identical" in i for i in out["data_quality"]["issues"])


def test_the_planner_view_shows_the_warning_when_there_is_one():
    from prophet_agent.tools.timesfm_tool import _compact
    q = {"0.1": [0.5], "0.5": [1.0], "0.9": [1.5]}
    flagged = {"point": [1.0], "quantiles": q, "config": {}, "data_quality": {"verdict": "warnings", "issues": ["x"], "n_points": 5, "dates": "not given"}}
    clean = {"point": [1.0], "quantiles": q, "config": {}, "data_quality": {"verdict": "ok", "issues": [], "n_points": 5, "dates": "not given"}}
    assert _compact(flagged)["data_quality"]["issues"] == ["x"]
    assert "data_quality" not in _compact(clean)


def _weekdays(n: int, start: dt.date = dt.date(2025, 1, 1), skip: frozenset = frozenset()) -> list[str]:
    """n consecutive weekdays from start, leaving out the indices in skip."""
    out, d, i = [], start, 0
    while len(out) < n:
        if d.weekday() < 5:
            if i not in skip:
                out.append(d.isoformat())
            i += 1
        d += dt.timedelta(days=1)
    return out


def test_a_business_day_history_with_no_gap_is_not_flagged_for_its_weekends():
    # Trading days only: every weekend is a 3-day gap, which is the calendar, not a missing period.
    dates = _weekdays(60)
    r = profile([100.0 + i for i in range(60)], dates)
    assert r["verdict"] == "ok", r["issues"]


def test_a_missing_business_day_is_still_flagged_once():
    dates = _weekdays(60, skip=frozenset({20}))
    r = profile([100.0 + i for i in range(len(dates))], dates)
    assert r["verdict"] == "warnings"
    assert any(i == "1 period missing between dates" for i in r["issues"]), r["issues"]


def test_a_calendar_daily_history_with_a_missing_day_is_still_flagged_once():
    dates = [(dt.date(2025, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(30) if i != 10]
    r = profile([1.0 + i for i in range(len(dates))], dates)
    assert any(i == "1 period missing between dates" for i in r["issues"]), r["issues"]
