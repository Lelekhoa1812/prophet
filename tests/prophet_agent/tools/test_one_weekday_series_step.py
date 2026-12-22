"""The forecast record of a weekly series on one weekday states a 7-day step, not a business-day week of 5 steps.

Defect (audit, timesfm_tool.py _run, A6-04 path): a weekly series with every date on one weekday was recorded with
weekly_cycle_steps = 5 and series_step_unit = "business day". Real business-day data must still be recorded that way.
"""
import sys
from datetime import date, timedelta

import numpy as np
import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast


class _StubEngine:
    checkpoint = "stub-checkpoint"
    global_context = 16

    def forecast_batch(self, series_list, horizon):
        n = len(series_list)
        point = np.stack([np.full(horizon, float(np.asarray(x)[-1])) for x in series_list])
        q = np.tile(np.linspace(0, 8, 9), (n, horizon, 1))
        return Forecast(point, q)


@pytest.fixture()
def stub_engine(monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _StubEngine()))


def _dates_on_one_weekday(weekday, n):
    start = date(2024, 1, 1)
    first = start + timedelta(days=(weekday - start.weekday()) % 7)
    return [(first + timedelta(days=7 * i)).isoformat() for i in range(n)]


def _business_dates(n):
    return [str(d) for d in np.busday_offset("2024-01-01", np.arange(n), roll="forward")]


def _record(monkeypatch, dates):
    from prophet_agent.tools.timesfm_tool import _run
    timesfm_tool = sys.modules["prophet_agent.tools.timesfm_tool"]
    monkeypatch.setattr(timesfm_tool, "resolve_series", lambda args: [("series", np.arange(len(dates), dtype=float) + 50)])
    monkeypatch.setattr(timesfm_tool, "run_dates", lambda args, name: dates)
    return _run({"source": {"run_id": "ab" * 16}, "horizon": 3}, "k")


def test_weekly_dates_on_one_weekday_record_a_seven_day_step_and_no_business_week(stub_engine, monkeypatch):
    out = _record(monkeypatch, _dates_on_one_weekday(0, 60))
    assert out["config"]["series_step"] == 7.0
    assert "weekly_cycle_steps" not in out["config"], "one date a week is not a five-step business week"
    assert "series_step_unit" not in out["config"]


def test_business_days_with_a_holiday_still_record_a_five_step_week(stub_engine, monkeypatch):
    dates = _business_dates(60)
    del dates[20]                                    # a holiday leaves a two-day gap; the step is still one business day
    out = _record(monkeypatch, dates)
    assert out["config"]["weekly_cycle_steps"] == 5
    assert out["config"]["series_step_unit"] == "business day"
