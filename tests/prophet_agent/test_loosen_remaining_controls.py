"""Owner request 2026-12-28: loosen remaining process gates that choose the next step for the model.

Facts still block. Coverage, map recording, lane retries and checklist order stay the planner's judgement.
"""
from __future__ import annotations

from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from tests.prophet_agent.test_research_plan import GOAL, PLAN, Brain, _forget, store  # noqa: F401


def test_a_finish_without_a_map_is_not_intercepted(store):
    brain = Brain()
    tools = {n: Tool(n, lambda args, key: {"ok": True}, idempotent=True) for n in ("web_research", "driver_map")}
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    out = Runtime(store, owner="r1").run(mid, goal_program(GOAL, tools, brain, GoalConfig(max_iterations=6, research_plan=True)))
    assert out["result"]["status"] == "met"
    assert brain.asked.count("plan") == 1 and brain.asked.count("eval") == 1
    assert "none are recorded" in brain.seen["plan"][0]


def test_refused_lanes_stay_on_offer(store):
    class LaneBrain(Brain):
        def __init__(self):
            super().__init__()
            self.enums = []
            self.n = 0

        def decide(self, messages, schema, name):
            if name == "plan":
                text = " ".join(str(m.get("content") or "") for m in messages)
                if "You are research lane" in text:
                    return super().decide(messages, schema, name)
                self.enums.append(list(schema["properties"]["action"]["enum"]))
                self.n += 1
                if self.n <= 3:
                    self.asked.append(name)
                    self.seen.setdefault(name, []).append(messages[-1]["content"])
                    return {"action": "lanes", "lanes": [{"task": "the same brief again"}], "rationale": "retry"}
            return super().decide(messages, schema, name)

    brain = LaneBrain()
    tools = {n: Tool(n, lambda args, key: {"ok": True}, idempotent=True) for n in ("web_research", "driver_map")}
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    Runtime(store, owner="r1").run(mid, goal_program(GOAL, tools, brain, GoalConfig(max_iterations=8, research_plan=True)))
    assert brain.enums, "the lead was asked to plan"
    assert all("lanes" in enum for enum in brain.enums)
