"""Regressions from the GOLD answer in panel round 20261206-083521."""

from prophet_agent.runtime import grounding
from prophet_agent.runtime import prediction_quality as pq


def test_unmarked_rounded_options_range_is_replaced_with_the_printed_benchmark_values():
    history = [{"kind": "tool", "tool": "market_benchmark", "result": {
        "kind": "gvz", "implied_vol": 29.18,
        "implied_range": [{"months": 12, "q10": 2902.167, "q90": 5030.7378}],
    }}]
    answer = "The GVZ options-implied 12-month range is $2,890–$5,050 (vol 29.2%)."

    check = pq.check_market_ranges(answer, history)
    assert check and check["ok"] is False

    fixed = pq.fix_market_ranges(answer, history)

    assert "$2,902–$5,031" in fixed
    assert pq.check_market_ranges(fixed, history) is None
    assert grounding.unverified(fixed, history, "Forecast the gold price") == []


def test_marking_a_range_approximate_does_not_exempt_its_endpoints():
    history = [{"kind": "tool", "tool": "market_benchmark", "result": {
        "kind": "gvz", "implied_vol": 29.18,
        "implied_range": [{"months": 12, "q10": 2902.167, "q90": 5030.7378}],
    }}]
    answer = "The GVZ options-implied 12-month range is about $2,890–$5,050."

    check = pq.check_market_ranges(answer, history)
    assert check and check["ok"] is False
    assert grounding.unverified(answer, history, "Forecast the gold price") == ["2,890", "5,050"]

    exact = "The GVZ options-implied 12-month range is $2,902–$5,031."
    assert pq.check_market_ranges(exact, history) is None
    assert grounding.unverified(exact, history, "Forecast the gold price") == []
