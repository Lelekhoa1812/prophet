"""Three refused lane plans in a row pause lanes for one decision (owner, 31 December 2026).

Motivation (AUD/USD run, 2026-12-31): the lead asked for researchers whose briefs had already run 40 times in a row, 69 times in
all, and never made the forecast. Lanes stay on offer after refusals (28 December); this only stops the repeat.
"""
from __future__ import annotations

from prophet_agent.runtime import goal
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from tests.prophet_agent.test_research_plan import GOAL, Brain, store  # noqa: F401

REFUSED = {"kind": "lanes", "error": "every lane in this plan already ran in this mission"}
RAN = {"kind": "lanes", "lanes": []}
TOOL = {"kind": "tool", "tool": "web_search", "result": {}}


def test_the_count_is_of_refusals_in_a_row():
    assert goal.lanes_paused([RAN, REFUSED, REFUSED, REFUSED])
    assert goal.lanes_paused([REFUSED, REFUSED, {"kind": "delegate", "error": "x"}])
    assert not goal.lanes_paused([REFUSED, REFUSED])
    assert not goal.lanes_paused([REFUSED, REFUSED, REFUSED, TOOL])       # the next step was taken: offered again
    assert not goal.lanes_paused([REFUSED, TOOL, REFUSED, REFUSED])
    assert not goal.lanes_paused([])


class LaneBrain(Brain):
    """Asks for the same research until lanes are taken off offer, then does one other thing and asks again."""

    def __init__(self):
        super().__init__()
        self.offers: list[tuple[bool, str]] = []

    def decide(self, messages, schema, name):
        if name != "plan" or any("You are research lane" in str(m.get("content") or "") for m in messages):
            return super().decide(messages, schema, name)
        offered = "lanes" in schema["properties"]["action"]["enum"]
        self.offers.append((offered, " ".join(str(m.get("content") or "") for m in messages)))
        if len(self.offers) > 9:
            return {"action": "finish", "answer": "done", "rationale": "enough"}
        if offered:
            return {"action": "lanes", "lanes": [{"task": "the same brief again"}], "rationale": "retry"}
        return {"action": "call_tool", "tool": "web_research", "args": {}, "rationale": "something else"}


def test_lanes_are_withheld_for_one_decision_after_three_refusals(store):
    brain = LaneBrain()
    tools = {n: Tool(n, lambda args, key: {"ok": True}, idempotent=True) for n in ("web_research", "driver_map")}
    mid = store.create_mission(GOAL, {"max_tool_calls": 40})
    Runtime(store, owner="r1").run(mid, goal_program(GOAL, tools, brain, GoalConfig(max_iterations=12, research_plan=True)))
    offered = [o for o, _ in brain.offers]
    assert False in offered, offered
    at = offered.index(False)
    assert offered[at - 3:at] == [True, True, True], offered
    assert "not offered for this one step" in brain.offers[at][1]
    assert offered[at + 1] is True, offered
