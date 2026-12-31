"""Month-end values passed as averages get a note (owner, 31 December 2026).

Motivation (AUD/USD run, 2026-12-31): the question asked for monthly averages, every series was built with the last value of
each month, and the answer called the forecast a monthly average. Advice only: nothing is blocked.
"""
from __future__ import annotations

from datetime import date

import pytest

from prophet_agent.runtime import answer_facts, contracts

GOAL = "Forecast the monthly average AUD/USD exchange rate for the next 6 months."
ANSWER = "The monthly average forecast is 0.66."


def cell(run_id, code, carry=()):
    args = {"code": code, **({"carry": [{"run_id": r, "file": "out/x.csv"} for r in carry]} if carry else {})}
    return {"kind": "tool", "tool": "sandbox_python", "args": args, "result": {"ok": True, "run_id": run_id}}


def forecast(run_id, tool="timesfm_forecast"):
    return {"kind": "tool", "tool": tool, "args": {"source": {"run_id": run_id, "file": "out/s.json"}}, "result": {"ok": True}}


@pytest.mark.parametrize("code", [
    "monthly = df.resample('ME').last()",
    "m = df.resample('ME')['AUD_USD'].last()",
    "m = df.resample(rule='M').agg('last')",
    "m = df.resample('ME').agg({'AUD_USD': 'last'})",
    "m = df.groupby(df['date'].dt.to_period('M'))['v'].last()",
    "s = pl.build_series(df, date='d', value='v', freq='M', agg='last')",
])
def test_a_series_built_from_last_values_is_noted(code):
    history = [cell("a", code), cell("b", "save_series(s)", carry=["a"]), forecast("b")]
    note = answer_facts.month_end_given_as_average(GOAL, history)
    assert note and "last value" in note and "monthly average" in note, note


def test_the_lineage_is_followed_into_sub_agents_and_backtests():
    history = [{"kind": "subagent", "evidence": [cell("a", "df.resample('ME').last()")]},
               cell("b", "x = 1", carry=["a"]), forecast("b", "backtest_series")]
    assert answer_facts.month_end_given_as_average(GOAL, history)


@pytest.mark.parametrize("history", [
    [cell("a", "df.resample('ME').mean()"), forecast("a")],
    # A mean anywhere in the lineage: the last values may belong to a covariate (a policy rate), so nothing is said.
    [cell("r", "rates.resample('ME').last()"), cell("a", "fx.resample('ME').mean()", carry=["r"]), forecast("a")],
    [cell("a", "df.resample('ME').last()"), forecast("zz")],          # the forecast's series came from elsewhere
    [cell("a", "df.resample('ME').last()")],                          # nothing was forecast
    [cell("a", "print(df.tail().last('3D'))"), forecast("a")],
])
def test_no_note_without_clear_evidence(history):
    assert answer_facts.month_end_given_as_average(GOAL, history) is None


@pytest.mark.parametrize("goal,period", [
    ("Forecast average monthly sales for 2027.", "monthly average"),
    ("What will the quarterly average oil price be?", "quarterly average"),
    ("Forecast the annual average cash rate.", "annual average"),
    ("Forecast the gold price at the end of each month.", None),
    ("Forecast monthly sales and compare with the industry average.", None),
])
def test_only_a_question_that_asks_for_a_period_average_is_noted(goal, period):
    note = answer_facts.month_end_given_as_average(goal, [cell("a", "df.resample('ME').last()"), forecast("a")])
    assert (period in note) if period else note is None


def test_the_answer_checks_carry_it_as_advice():
    history = [cell("a", "df.resample('ME').last()"), forecast("a")]
    checks = contracts.check_answer(ANSWER, history, goal=GOAL)
    hit = [c for c in checks if c.get("name") == "answer_series_is_the_average_asked_for"]
    assert hit and hit[0]["severity"] == "note", checks
    assert not [c for c in contracts.blocking(checks) if c.get("name") == "answer_series_is_the_average_asked_for"]


# The same run gave the June range beside a flat line "for each month", tested dates it never tested, and a December that
# held 24 days as a full month. The writer and final check are told what the ledger holds (owner, 31 December 2026).

class Ledger:
    def __init__(self, **results):
        self.results = results

    def tool_results(self, mission_id, tool):
        return self.results.get(tool, [])


class Context:
    mission_id = "m"

    def __init__(self, **results):
        self.store = Ledger(**results)


# The stored result's own shape, as the live ledger of 31 December holds it.
FORECAST = {"point": [0.658, 0.669], "quantiles": {"0.1": [0.630089, 0.606231], "0.9": [0.684812, 0.729104]},
            "future_dates": ["2027-01-31", "2027-06-30"],
            "last_observed": {"value": 0.6525, "date": "2026-12-31", "period_unfinished": True}}
WINDOWS = {"horizon": 6, "per_origin": [{"window_start_date": "2015-01-31", "window_end_date": "2015-06-30"},
                                        {"window_start_date": "2026-07-31", "window_end_date": "2026-12-31"}]}


def facts(**results):
    from prophet_agent.runtime.goal import _ledger_facts
    return _ledger_facts(Context(**results))


def test_each_periods_range_is_stated_with_whose_it_is():
    text = facts(timesfm_forecast=[FORECAST])
    assert "0.658 (2027-01-31, range 0.6301 to 0.6848)" in text and "0.669 (2027-06-30, range 0.6062 to 0.7291)" in text, text
    assert "own range" in text and "around TimesFM's median" in text


def test_an_unfinished_last_period_is_stated():
    text = facts(timesfm_forecast=[FORECAST])
    assert "2026-12-31" in text and "had not ended" in text, text
    done = {**FORECAST, "last_observed": {"value": 0.6525, "date": "2026-11-30"}}
    assert "had not ended" not in facts(timesfm_forecast=[done])


def test_the_tested_dates_are_stated():
    text = facts(backtest_series=[WINDOWS], timesfm_forecast=[FORECAST])
    assert "2015-01-31 to 2026-12-31" in text, text
    assert "Backtests tested" not in facts(timesfm_forecast=[FORECAST])


def test_a_backtest_row_names_the_first_date_of_its_window():
    from prophet_agent.forecast.rolling import _per_origin_rows
    dates = [f"2026-{m:02d}-28" for m in range(1, 13)]
    row = _per_origin_rows([6], 3, {}, None, [], dates)[0]
    assert row["window_start_date"] == "2026-07-28" and row["window_end_date"] == "2026-09-28"


@pytest.mark.parametrize("dates,today,unfinished", [
    (["2026-11-30", "2026-12-31"], date(2026, 12, 31), True),     # the month is not over until its last day is
    (["2026-12-30", "2026-12-31"], date(2026, 12, 31), False),    # a daily value dated today is that day's
])
def test_a_month_labelled_today_has_not_ended(dates, today, unfinished):
    from prophet_agent.tools.timesfm_tool import _last_observed
    assert bool(_last_observed([1.0, 2.0], dates, today=today).get("period_unfinished")) is unfinished


# Review of 31 December: inputs the first version got wrong.

@pytest.mark.parametrize("previous", ["NaT", None, "bad"])
def test_a_future_label_is_unfinished_even_when_the_date_before_it_cannot_be_read(previous):
    from prophet_agent.tools.timesfm_tool import _last_observed
    out = _last_observed([1.0, 2.0, 3.0], ["2026-10-31", previous, "2027-01-31"], today=date(2026, 12, 31))
    assert out["period_unfinished"] is True


def test_a_gap_before_todays_value_does_not_make_a_daily_series_unfinished():
    from prophet_agent.tools.timesfm_tool import _last_observed
    assert "period_unfinished" not in _last_observed([1.0, 2.0], ["2026-10-02", "2026-12-31"], today=date(2026, 12, 31))


@pytest.mark.parametrize("code", [
    "m = df.groupby(pd.Grouper(freq='M')).last()",
    "m = df.asfreq('ME')",
    "m = df.groupby(df.index.to_period('M')).tail(1)",
    "m = (df.groupby(df.index.to_period('M'))\n     ['AUD'].last())",
])
def test_other_ways_of_taking_the_period_end_are_seen(code):
    assert answer_facts.month_end_given_as_average(GOAL, [cell("a", code), forecast("a")])


def test_a_grouped_mean_is_not_read_as_period_end():
    history = [cell("a", "m = df.groupby(pd.Grouper(freq='M')).mean()"), forecast("a")]
    assert answer_facts.month_end_given_as_average(GOAL, history) is None


def test_odd_history_entries_do_not_break_the_checks():
    history = [{"kind": "tool", "tool": "sandbox_python", "args": {"code": "x", "carry": 5}, "result": {"run_id": "a"}},
               {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"run_id": ["b"]}}, forecast("a")]
    assert answer_facts.month_end_given_as_average(GOAL, history) is None
    missing = {**FORECAST, "quantiles": {"0.1": [0.5, None], "0.9": [0.7, 0.8]}}
    assert "TimesFM returned" in facts(timesfm_forecast=[missing])


# Second AUD/USD run, 2026-12-31: the answer called an uncalibrated range calibrated.

def pack(rule="timesfm", calibrated=False, scored=None):
    centre = {"rule": rule, **({"band": {"coverage_scored": scored}} if scored is not None else {})}
    return {"forecast": {"centre": centre, "config": {"band": {"calibrated": calibrated}}}}


def test_an_uncalibrated_range_is_stated():
    text = facts(forecast_report=[pack()])
    assert "was not calibrated" in text and "not tested" not in text, text


def test_a_range_moved_onto_another_centre_and_not_scored_is_said_to_be_untested():
    text = facts(forecast_report=[pack("recent_drift")])
    assert "was not calibrated" in text and "was not tested on past windows" in text, text


@pytest.mark.parametrize("result", [pack(calibrated=True), pack("combination", scored=0.81), {"forecast": None}, {}])
def test_a_calibrated_or_scored_range_is_not_commented_on(result):
    assert "calibrated" not in facts(forecast_report=[result])


# Review, 31 December: the stored record's band_source says how the range was made; the flag under it does not.

def sourced(source, rule="timesfm"):
    out = pack(rule)
    out["forecast"]["config"]["band_source"] = source
    return out


@pytest.mark.parametrize("source", ["calibrated", "checked", "combination", "pooled", "pooled_blend"])
def test_a_range_made_or_checked_another_way_is_not_called_uncalibrated(source):
    assert "calibrated" not in facts(forecast_report=[sourced(source)])


def test_a_recentred_range_is_said_to_be_moved_and_untested():
    assert "not tested on past windows" in facts(forecast_report=[sourced("recentred", "naive")])
    assert "moved" not in facts(forecast_report=[sourced("raw", None)])
