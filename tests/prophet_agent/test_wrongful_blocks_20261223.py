"""Correct answers that a check refused, found in the stored missions of 2026-12-23, and the faults beside them that still block."""
import pytest

from prophet_agent.runtime import contracts, grounding, prediction_quality as pq
from prophet_agent.tools import report_tool

FC = {"point": [4.7, 4.83], "quantiles": {"0.1": [3.9, 2.102], "0.9": [5.6, 9.040]}, "future_dates": ["2027-11-30", "2031-11-30"],
      "last_observed": {"value": 4.6, "date": "2026-11-30"}}
CALL = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True, "forecast": FC}, "full": {"forecast": FC}}
GOAL = "Forecast the cash rate"


@pytest.mark.parametrize("words", ["at the final step (2031-11-30)", "at 30 November 2031", "after 12 months", "by the 5-year mark"])
def test_a_date_or_a_span_beside_a_range_is_not_a_forecast_figure(words):
    assert pq.check_answer_centre(f"The forecast {words} has a range of 2.102% to 9.040%.", [CALL]) is None


def test_a_wrong_centre_beside_a_date_still_blocks():
    found = pq.check_answer_centre("The forecast for 2031-11-30 is 11.5%, range 2.102% to 9.040%.", [CALL])
    assert found["severity"] == "block" and "11.5" in found["detail"]


def test_the_market_price_check_is_advice_and_an_invented_price_is_still_refused():
    assert contracts._check("answer_market_price", False, "x")["severity"] == "note"
    assert grounding.unverified("Markets price a 37.3% chance of a cut.", [CALL], GOAL) == ["37.3%"]


@pytest.mark.parametrize("text", [
    "In our judgement the rate peaks at 5.20% in 2027, because inflation is slow to fall.",
    "The peak is 5.20% (judgement: inflation is slow to fall). The scenario then holds 5.20% for a year.",
    "| Year | Rate (our judgement) |\n| --- | --- |\n| 2027 | 5.20% |"])
def test_a_figure_introduced_as_judgement_may_be_stated(text):
    assert grounding.unverified(text, [CALL], GOAL) == []


@pytest.mark.parametrize("text", [
    "The rate peaks at 5.20% in 2027.",
    "The rate peaks at 5.20% in 2027. In our judgement 5.20% is high.",
    "In the Board's judgement the rate peaks at 5.20%.",
    "This is not a judgement: the rate peaks at 5.20%.",
    "| Year | Our judgement |\n| 2027 | high |\n\nThe rate peaks at 5.20%."])
def test_an_unmarked_figure_or_another_bodys_judgement_still_needs_a_source(text):
    assert "5.20%" in grounding.unverified(text, [CALL], GOAL)


def test_a_server_status_is_not_a_figure_and_a_count_of_errors_is():
    assert grounding.unverified("The source failed with ABS SDMX 503 errors and HTTP 429.", [CALL], GOAL) == []
    assert grounding.unverified("There were 503 homes sold.", [CALL], GOAL) == ["503"]


def test_the_forecast_table_names_its_range():
    assert "80% range" in report_tool._table(FC)["range"]


def _run(code, stdout):
    return {"kind": "tool", "tool": "sandbox_python", "args": {"code": code}, "result": {"stdout": stdout}}


def test_a_number_once_typed_in_code_still_counts_when_a_later_run_computes_it():
    """Audit 2, 2026-12-23: "target band 2.5" typed in a chart title blanked every later 2.5 the sandbox computed."""
    from prophet_agent.runtime import grounding
    hist = [_run('plt.title("Target band 2.5 to 3.1")\nprint("saved")', "saved"),
            _run("print(res)", "mean absolute error 2.5\nforecast 3.1 for the March quarter")]
    seen = " ".join(grounding._observed(hist))
    assert "2.5" in seen and "3.1" in seen


def test_a_typed_number_echoed_with_its_own_words_is_still_not_evidence():
    from prophet_agent.runtime import grounding
    code = 'L.add("seasonal strength 0.34; outliers 1.7% of points")\nprint(L)\nprint("0.88")'
    seen = " ".join(grounding._observed([_run(code, "- seasonal strength 0.34; outliers 1.7% of points\n0.88\nscale 1.7 measured")]))
    assert "0.34" not in seen and "0.88" not in seen and "scale 1.7 measured" in seen and "outliers 1.7" not in seen
