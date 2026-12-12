"""S-eval-2: the evaluator names typed gaps from evaluator.v17, and a gap that refers to a check that passed is dropped."""
import jsonschema

from prophet_agent import prompts
from prophet_agent.runtime import goal


def test_v17_schema_carries_optional_typed_gaps_and_older_versions_do_not():
    assert "gaps" not in goal.eval_schema_for("evaluator.v16")["properties"]
    schema = goal.eval_schema_for("evaluator.v17")
    jsonschema.validate({"verdict": "met", "reason": "ok"}, schema)              # gaps are optional
    jsonschema.validate({"verdict": "not_met", "reason": "r", "gaps": [{"kind": "check", "refers_to": "figures"}]}, schema)
    try:
        jsonschema.validate({"verdict": "not_met", "reason": "r", "gaps": [{"kind": "mood", "refers_to": "x"}]}, schema)
        raise AssertionError("an unknown kind must be refused")
    except jsonschema.ValidationError:
        pass


def test_a_refusal_whose_every_gap_is_a_settled_check_does_not_stand():
    v = {"verdict": "not_met", "reason": "range wrong",
         "gaps": [{"kind": "check", "refers_to": "answer_ranges_match_pack", "detail": "1.71 is not 1.7119"},
                  {"kind": "check", "refers_to": "Figures"}]}
    out, dropped = goal.drop_settled_gaps(v, {"answer_ranges_match_pack", "figures"})
    assert out["verdict"] == "met" and "answer_ranges_match_pack" in out["reason"]
    assert len(dropped) == 2


def test_a_gap_no_check_owns_keeps_the_refusal_with_only_that_gap():
    v = {"verdict": "not_met", "reason": "r",
         "gaps": [{"kind": "check", "refers_to": "figures"},
                  {"kind": "result", "refers_to": "scenario_forecast", "detail": "the two scenarios were never run"}]}
    out, dropped = goal.drop_settled_gaps(v, {"figures"})
    assert out["verdict"] == "not_met"
    assert out["gaps"] == [v["gaps"][1]] and dropped == [v["gaps"][0]]


def test_a_refusal_without_gaps_or_a_met_verdict_is_left_alone():
    for v in ({"verdict": "not_met", "reason": "prose only"}, {"verdict": "met", "reason": "ok",
                                                                "gaps": [{"kind": "check", "refers_to": "figures"}]}):
        assert goal.drop_settled_gaps(v, {"figures"}) == (v, [])


def test_v17_prompt_explains_gaps_and_v16_stays_current_until_its_replay():
    text = prompts.load("evaluator.v17").text
    assert "Gaps." in text and "refers_to" in text and "Settled by the checks" in text
    assert prompts.CURRENT["evaluator"] == "evaluator.v16"
    assert goal.evaluator_names_gaps("evaluator.v17") and not goal.evaluator_names_gaps()


def test_settled_facts_is_the_formatted_settled_checks(monkeypatch):
    monkeypatch.setattr(goal, "settled_checks", lambda *a, **k: {"figures": "all match", "market_stated": "stated"})
    out = goal.settled_facts("d", [], "", None)
    assert out == goal.SETTLED_HEADER + "\n- figures: all match\n- market_stated: stated"
