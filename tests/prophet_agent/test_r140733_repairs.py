"""Round 20261204-140733 (GOLD): the members check handed the answer a derived spread; the answer copied it and invented the other
member ends. Every figure below is synthetic."""
from prophet_agent.runtime import grounding, prediction_quality as pq


def _fc():
    return {"kind": "tool", "tool": "forecast_report", "args": {},
            "result": {"combination": {"weights": {"a": 0.3, "b": 0.3, "c": 0.4},
                                       "members_final_median": {"a": [3000.0, 3430.15], "b": [3000.0, 5001.38],
                                                                "c": [3000.0, 3860.28]}},
                       "forecast": {"quantiles": {"0.1": [3000.0, 3449.0], "0.5": [3000.0, 4326.0], "0.9": [3000.0, 5426.0]},
                                    "future_dates": ["2026-12-01", "2027-11-01"]}}}


def test_the_members_message_lists_every_stored_end_and_no_derived_spread():
    c = pq.check_members_stated("The centre ends at 4,326.", [_fc()])
    assert not c["ok"]
    assert "a 3,430" in c["detail"] and "c 3,860" in c["detail"] and "b 5,001" in c["detail"]
    assert "1,571" not in c["detail"]


def test_the_distance_between_the_highest_and_lowest_member_end_is_not_an_unverified_figure():
    answer = "The members end 1,571 apart, from 3,430 to 5,001."
    assert grounding.unverified(answer, [_fc()], "forecast gold") == []
    assert "1,600" in grounding.unverified("The members end 1,600 apart.", [_fc()], "forecast gold")
