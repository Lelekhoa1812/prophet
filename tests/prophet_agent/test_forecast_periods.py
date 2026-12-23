"""A quarterly forecast names each step's quarter, and a researcher's newer forecast counts as stored (inflation, 2026-12-23)."""
import pytest

from prophet_agent.forecast.calendar import quarter_names
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.tools import report_tool


def _call(dates, point, lo, hi, last="2026-09-01"):
    fc = {"point": point, "quantiles": {"0.1": lo, "0.9": hi}, "future_dates": dates, "last_observed": {"value": 3.8, "date": last}}
    return {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True, "run_id": "r", "forecast": fc}, "full": {"forecast": fc}}


ANNUAL = _call(["2027-12-31", "2028-12-31"], [3.94, 3.87], [1.98, 1.697], [7.42, 8.071], "2026-12-31")
QUARTERS = _call(["2026-12-01", "2027-03-01", "2027-06-01"], [3.588, 3.472, 3.443], [2.759, 2.156, 1.730], [4.770, 5.367, 5.962])
LANE = {"kind": "subagent", "agent_id": "a28", "lane": True, "answer": "done", "evidence": [QUARTERS]}
ANSWER = "Inflation is forecast at 3.5% (range 2.2% to 5.4%) for the March quarter and 3.4% (range 1.7% to 6.0%) for the June quarter 2027."


@pytest.mark.parametrize("dates", [["2026-10-01", "2027-01-01"], ["2026-12-01", "2027-03-01"], ["2026-12-31", "2027-03-31"]])
def test_every_way_publishers_stamp_a_quarter_gets_the_same_name(dates):
    assert quarter_names(dates) == ["December quarter 2026 (Oct to Dec)", "March quarter 2027 (Jan to Mar)"]


@pytest.mark.parametrize("dates", [["2026-11-01", "2027-02-01"], ["2026-11-01", "2026-12-01"], ["2026-12-31", "2027-12-31"], ["2026-12-01"],
                                   ["x", "y"], []])
def test_a_series_that_is_not_plainly_quarterly_gets_no_name(dates):
    assert quarter_names(dates) is None


def test_the_forecast_table_and_window_name_each_quarter():
    fc = QUARTERS["full"]["forecast"]
    assert [r["period"][:17] for r in report_tool._table(fc)["rows"]] == ["December quarter ", "March quarter 202", "June quarter 2027"]
    assert report_tool._window(fc)["last_period"].startswith("June quarter 2027")
    assert "period" not in report_tool._table(ANNUAL["full"]["forecast"])["rows"][0]
    one = {**fc, "point": [3.6], "quantiles": {"0.1": [2.8], "0.9": [4.8]}, "future_dates": ["2026-12-01"]}
    assert report_tool._table(one)["rows"][0]["period"].startswith("December quarter 2026")


def test_the_judge_is_told_the_last_quarter_with_data():
    facts = pq.pack_facts([QUARTERS])
    assert "the data ends with the September quarter 2026" in facts and "the December quarter 2026" in facts
    assert "periods:" not in pq.pack_facts([ANNUAL])


def test_a_range_from_a_newer_researcher_forecast_is_a_note_and_an_invented_one_still_blocks():
    assert pq.check_answer_band(ANSWER, [ANNUAL, LANE])["severity"] == "note"
    invented = ANSWER.replace("2.2% to 5.4%", "2.9% to 4.1%").replace("1.7% to 6.0%", "2.8% to 4.4%")
    assert pq.check_answer_band(invented, [ANNUAL, LANE])["severity"] == "block"


def test_a_researcher_forecast_older_than_the_delivered_one_does_not_excuse_the_answer():
    assert pq.check_answer_band(ANSWER, [LANE, ANNUAL])["severity"] == "block"
