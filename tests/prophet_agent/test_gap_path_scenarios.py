"""The answer written after refused finishes runs the scenario check too. Round 20261206-083521 (AURATE) shipped three
unlabelled judgement scenarios as met; the gap-answer path did not run scenarios_traced, so the same gap could ship
through that path."""
from prophet_agent.runtime import goal


def _scenario_history():
    scenario = {
        "kind": "tool",
        "tool": "scenario_forecast",
        "args": {"scenarios": [
            {"name": "Rate hike", "probability": 0.25, "evidence": "a figure no call of this mission returned"},
            {"name": "Hold", "probability": 0.75, "evidence": "a figure no call of this mission returned"},
        ]},
        "result": {"ok": True},
    }
    return [scenario]


def test_scenarios_traced_is_run_on_the_gap_answer_path():
    assert "scenarios_traced" in goal.ANSWER_SCOPED


def test_a_gap_answer_with_unlabelled_judgement_scenarios_is_noted_not_refused():
    text = "The rate is 4.1% and the hike is 25% likely."
    assert "scenarios_traced" not in [c["name"] for c in goal._gap_answer_claims(text, _scenario_history(), "")]
    noted = [c for c in goal.prediction_quality.prediction_checks(_scenario_history(), "", text) if not c["ok"]]
    assert "scenarios_traced" in [c["name"] for c in noted if c["severity"] == "note"]


def test_a_gap_answer_that_labels_the_judgement_is_not_flagged_for_the_label():
    text = "Scenario probabilities are judgement, not market prices: the hike 25%, hold 75%."
    flagged = [c for c in goal._gap_answer_claims(text, _scenario_history(), "") if c["name"] == "scenarios_traced"]
    # The label is present, so only the evidence-trace part can still fail; the label part must not be named.
    assert all("say so in the answer" not in str(c.get("detail", "")) for c in flagged)
