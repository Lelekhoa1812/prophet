"""A period label after today is not the date of a measurement (2026-12-29 comparison, S&P 500).

A month-end resample labelled the unfinished December 2026-12-31, and the answer reported the 28 December close as
"measured on 2026-12-31". The label stays (it is the series' period key); the record says the period had not ended.
"""
from datetime import date

from prophet_agent.artifacts.report_content import observed_when
from prophet_agent.tools.timesfm_tool import _last_observed

TODAY = date(2026, 12, 29)


def test_a_period_ending_after_today_is_marked_unfinished():
    out = _last_observed([1.0, 2.0], ["2026-11-30", "2026-12-31"], today=TODAY)
    assert out["date"] == "2026-12-31"
    assert out["period_unfinished"] is True
    assert "had not ended" in out["note"] and "2026-12-29" in out["note"]


def test_a_date_on_or_before_today_is_left_alone():
    for d in ("2026-12-29", "2026-11-30"):
        out = _last_observed([1.0, 2.0], ["2026-10-31", d], today=TODAY)
        assert "period_unfinished" not in out and "note" not in out


def test_a_label_that_is_not_an_iso_date_is_left_alone():
    out = _last_observed([1.0, 2.0], ["2026-Q3", "2026-Q4"], today=TODAY)
    assert "period_unfinished" not in out


def test_the_printed_phrase_names_the_period_not_a_measurement_day():
    assert observed_when({"date": "2026-12-31", "period_unfinished": True}) == "in the period ending 2026-12-31 (not over yet)"
    assert observed_when({"date": "2026-11-30"}) == "on 2026-11-30"
    assert observed_when({}) == "on –"
