"""Panel round 20261212-150513 (GOLD): on the last step of its part the lead finished, the evaluator passed the answer, and
model_probability_traced blocked it with the exact call to make. A "not met" verdict on the last step is a checkpoint, so the
next part goes on; a blocked "met" ended partial and the fix the check named never got its turn. It is now a checkpoint too,
unless the person asked to finish now or the check has failed the same way too often."""
from dataclasses import replace

from prophet_agent.runtime.goal import GoalConfig, goal_program
from tests.prophet_agent.test_goal_loop import ScriptedBrain, _gate_tools, call, finish, met, run, store  # noqa: F401


def _brain(n_finishes=3):
    return ScriptedBrain(plans=[call("sandbox_python"), call("timesfm_forecast")] + [finish()] * n_finishes,
                         evals=[met("forecast 1, 2, 3")] * n_finishes)


def test_a_check_blocking_the_last_step_of_a_part_is_a_checkpoint(store, monkeypatch):
    monkeypatch.setattr("prophet_agent.runtime.prediction_quality.check_fundamentals", lambda *a, **k: None)   # its own tests
    for steps in range(3, 8):
        _, out = run(store, goal_program("forecast", _gate_tools(), _brain(steps), GoalConfig(max_iterations=steps)))
        res = out["result"]
        if res["status"] == "checkpoint" and "baseline_compared" in str(res.get("reason")):
            assert res.get("draft"), "the answer written so far is kept for answer-now"
            return
        assert res["status"] != "partial", (steps, res.get("reason"))
    raise AssertionError("no part ended on a blocked last step")


def test_a_person_who_asked_to_finish_now_still_gets_the_partial_answer(store, monkeypatch):
    monkeypatch.setattr("prophet_agent.runtime.prediction_quality.check_fundamentals", lambda *a, **k: None)
    _, out = run(store, goal_program("forecast", _gate_tools(), _brain(12),
                                     replace(GoalConfig(max_iterations=14), finish_now=True)))
    assert out["result"]["status"] == "partial"           # never a checkpoint: the person chose to stop here
