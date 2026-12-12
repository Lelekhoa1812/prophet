"""Panel round 20261212-160928 (GOLD): Kalshi priced "Fed funds rate above 4.25% by Jan 27 2027" at 0.745; with the recession
model's 0.114 and a 0.1 judgement branch the scenarios held 0.96 and were refused with "drop it, or lower the weights". The
lead lowered the market probability, the evaluator refused a market label off its price, and the mission stalled between the
two. The refusal now names the scenario that is the base case, or the room left for judgement, and never asks to lower a
market or model probability."""
import pytest

from prophet_agent.forecast import scenarios as sc

REC = {"name": "US recession within 12 months", "probability": 0.114, "probability_source": "model", "shift_pct": 8,
       "evidence": "recession_probability step 8"}
FED = {"name": "Fed funds rate above 4.25% by Jan 27 2027", "probability": 0.745, "probability_source": "market",
       "shift_pct": 5, "evidence": "prediction_markets step 11; https://kalshi.com/markets/kxfed#KXFED-27JAN"}
TRUCE = {"name": "US-China tariff truce ends Jan 10 2027", "probability": 0.1, "probability_source": "judgement",
         "shift_pct": 3, "evidence": "event_calendar step 7"}


def _refusal(scenarios):
    with pytest.raises(ValueError, match="leaves no base case") as err:
        sc.validate(scenarios, 12, None)
    return str(err.value)


def test_a_market_scenario_holding_most_of_the_weight_is_named_as_the_base_case():
    msg = _refusal([REC, FED, TRUCE])
    assert "'Fed funds rate above 4.25% by Jan 27 2027' holds 0.745 by itself" in msg
    assert "Drop it from the scenarios" in msg and "do not lower it" in msg
    assert "lower the weights" not in msg


def test_judgement_pushing_the_total_over_is_told_the_room_left():
    a = dict(FED, name="hawkish hold", probability=0.45)
    b = dict(REC, probability=0.40)
    msg = _refusal([a, b, dict(TRUCE, probability=0.11)])
    assert "the market and model scenarios hold 0.850" in msg and "0.100 together at most" in msg


def test_a_judgement_scenario_holding_most_of_the_weight_is_named_without_the_source_clause():
    msg = _refusal([dict(TRUCE, probability=0.9), dict(REC, probability=0.08)])
    assert "'US-China tariff truce ends Jan 10 2027' holds 0.900 by itself" in msg and "do not lower it" not in msg


def test_scenarios_within_the_cap_are_unchanged():
    assert len(sc.validate([REC, dict(FED, probability=0.3), TRUCE], 12, None)) == 3
