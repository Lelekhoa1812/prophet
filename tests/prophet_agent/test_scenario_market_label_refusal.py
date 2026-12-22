"""A 'market' label is checked at the scenario_forecast call, not only at the finish (owner decision 2026-12-13)."""
from prophet_agent.runtime import prediction_quality as pq


def _history():
    event = {"title": "Fed funds rate after Jan 2027 meeting?", "url": "https://kalshi.com/markets/kxfed#KXFED-27JAN",
             "exclusive": False, "coherent": True,
             "markets": [{"ends": "2027-01-27", "label": "Above 4.25%", "thin": False, "volume": 15901, "yes": 0.77,
                          "question": "Will the upper bound of the federal funds rate be above 4.25% following the Fed's "
                                      "Jan 27, 2027 meeting?"}]}
    return [{"kind": "tool", "step": 10, "tool": "prediction_markets", "args": {}, "result": {"events": [event]},
             "full": {"events": [event]}}]


def test_a_market_label_with_no_matching_price_is_refused_with_the_stored_price():
    # Round 20261213-172324 (GOLD): "Fed holds rates higher for longer" at 0.386 labelled market; Kalshi priced Above 4.25% at 77.0%.
    s = {"name": "Fed holds rates higher for longer", "probability": 0.386, "probability_source": "market",
         "evidence": "prediction_markets Kalshi (step 10): Fed funds rate after Jan 2027 meeting: Above 4.25%: 77.0%"}
    out = pq.scenario_market_label_refusal([s], _history())
    assert out and "0.77" in out and "Market prices this mission read" in out and "judgement" in out


def test_a_market_label_that_matches_its_stored_price_runs():
    s = {"name": "Fed funds rate above 4.25% after 27 Jan 2027 meeting", "probability": 0.77, "probability_source": "market",
         "evidence": "prediction_markets step 10 (Kalshi 'Above 4.25%: 77.0%')"}
    assert pq.scenario_market_label_refusal([s], _history()) is None


def test_a_judgement_scenario_with_no_matching_contract_runs():
    s = {"name": "A tariff shock hits gold", "probability": 0.05, "probability_source": "judgement",
         "evidence": "web_research step 4: tariff truce runs to 10 Jan 2027"}
    assert pq.scenario_market_label_refusal([s], _history()) is None


def test_a_judgement_made_beside_a_priced_contract_runs_and_is_noted_for_the_judge():
    # Owner decision, 2026-12-22: which probability to trust is the lead's to argue; only a false 'market' label is refused.
    s = {"name": "Fed funds rate above 4.25% after 27 Jan 2027 meeting", "probability": 0.6, "probability_source": "judgement",
         "evidence": "web_research step 4: two dissents at the last meeting"}
    assert pq.scenario_market_label_refusal([s], _history()) is None


def test_a_call_with_no_probability_source_is_left_to_the_other_checks():
    assert pq.scenario_market_label_refusal([{"name": "x", "probability": 0.1}], _history()) is None
    assert pq.scenario_market_label_refusal([], []) is None
