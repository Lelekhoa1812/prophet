"""An answer is checked against the forecast a sub-agent ran, and the lead reads that forecast as stored (GOLD, 2026-12-23)."""
from prophet_agent.runtime import contracts, goal as g, prediction_quality as pq

FC = {"point": [3677.974, 3575.681], "quantiles": {"0.1": [3551.375, 2839.762], "0.9": [3817.165, 4483.596]},
      "future_dates": ["2026-12-23", "2027-06-16"], "last_observed": {"value": 3615.5, "date": "2026-12-22"}}
CALL = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True, "run_id": "d48", "forecast": FC}, "full": {"forecast": FC}}
LANE = {"kind": "subagent", "agent_id": "a31", "lane": True, "status": "partial", "answer": "Day 126: $2,666.35", "evidence": [CALL]}
WRONG = ("**Gold is forecast to fall to $2,666 per troy ounce by mid-June 2027, with a calibrated 80% range of $2,839 to $4,484.** "
         "It was $3,615.50 on 22 December.")
RIGHT = WRONG.replace("$2,666", "$3,576")


def _failed(answer, history):
    return {c["name"] for c in pq.prediction_checks(history, "Forecast the gold price", answer) if not c["ok"]}


def test_a_figure_outside_the_range_it_is_given_with_is_refused_with_the_stored_centre():
    check = pq.check_answer_centre(WRONG, [CALL])
    assert not check["ok"] and "3575.68" in check["detail"] and check["severity"] == "block"
    assert "answer_centre_matches_pack" in _failed(WRONG, [LANE])
    assert "answer_centre_matches_pack" not in _failed(RIGHT, [LANE])


def test_the_last_value_or_another_steps_centre_beside_the_range_is_no_fault():
    for text in ("From $3,615.50 the 80% range is $3,551 to $3,817.", "From $5,100 in 2025, the centre is $3,576, range $2,839 to $4,484."):
        assert pq.check_answer_centre(text, [CALL]) is None


def test_a_forecast_run_by_one_sub_agent_counts_as_stored():
    names = {c["name"] for c in contracts.check_answer(RIGHT, [LANE], goal="Forecast the gold price") if not c["ok"]}
    assert "answer_forecast_stored" not in names
    assert contracts.with_pack([LANE]) == [LANE, CALL]


def test_the_leads_own_forecast_comes_first_and_two_forecasting_agents_are_left_alone():
    assert contracts.with_pack([LANE, CALL]) == [LANE, CALL]
    assert contracts.with_pack([LANE, {**LANE, "agent_id": "a32"}]) == [LANE, {**LANE, "agent_id": "a32"}]


def test_the_lead_reads_the_stored_forecast_before_the_sub_agents_words():
    view = g._view(LANE)
    assert view["_forecast_as_stored"]["forecast.point"][-1] == 3575.681
    assert sorted(view)[0] == "_forecast_as_stored"


def test_a_second_stored_range_in_the_same_sentence_is_no_fault():
    assert pq.check_answer_centre("The range widens from 3,551-3,817 in December to 2,840-4,484 by June.", [CALL]) is None
