"""A lead that stalls gets one last turn to record its impact map and finish, before the run is written up (owner, 2026-12-24).

Three of four live goals of 2026-12-23 ended partial on a repeated step, and a stopped run had no impact map, because the map is
recorded just before finishing.
"""
from __future__ import annotations

from prophet_agent.runtime import goal as goal_mod
from prophet_agent.runtime.goal import GoalConfig, goal_program
from tests.prophet_agent.test_goal_loop import ScriptedBrain, _tool, call, finish, met, run, store  # noqa: F401


class Seeing(ScriptedBrain):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.seen = []

    def decide(self, messages, schema, name):
        if name == "plan":
            self.seen.append(messages[-1]["content"])
        return super().decide(messages, schema, name)


def _program(brain):
    return goal_program("g", {"a": _tool("a", lambda args, key: {"same": True})}, brain,
                        GoalConfig(max_iterations=12, stall_window=3))


def test_after_the_changes_of_strategy_the_lead_is_told_to_record_and_finish(store):
    repeats = 3 + goal_mod.MAX_PIVOTS
    brain = Seeing(plans=[call("a", {"k": 1})] * repeats + [finish()], evals=[met("done with what was found")])
    _, out = run(store, _program(brain))
    assert out["result"]["status"] == "met"
    assert "last turn" in brain.seen[-1] and "driver_map" in brain.seen[-1]
    assert sum("last turn" in s for s in brain.seen) == 1


def test_a_lead_that_repeats_again_on_its_last_turn_is_stopped(store):
    repeats = 3 + goal_mod.MAX_PIVOTS + 1
    brain = Seeing(plans=[call("a", {"k": 1})] * repeats, evals=[{"verdict": "not_met", "reason": "stuck"}])
    _, out = run(store, _program(brain))
    assert out["result"]["status"] == "stalled"
    assert brain.calls["plan"] == repeats


def test_the_last_turn_is_not_offered_when_no_step_remains(store):
    """A stall on the final allowed iteration writes up; it does not record a last-turn pivot that never runs."""
    repeats = 3 + goal_mod.MAX_PIVOTS
    brain = Seeing(plans=[call("a", {"k": 1})] * (repeats + 2), evals=[{"verdict": "not_met", "reason": "stuck"}])
    program = goal_program("g", {"a": _tool("a", lambda args, key: {"same": True})}, brain,
                           GoalConfig(max_iterations=repeats, stall_window=3))
    _, out = run(store, program)
    evidence = out["result"].get("evidence") or []
    last_turns = [h for h in evidence if h.get("kind") == "pivot" and h.get("why") == "last_turn"]
    # If a last-turn pivot is recorded, the lead must have been asked again; a pivot with no following plan is the eaten-guard bug.
    if last_turns:
        assert brain.calls["plan"] > repeats
    assert out["result"]["status"] in ("stalled", "partial", "met")
