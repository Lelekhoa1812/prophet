"""A run whose plan rests on outside factors is told that none are recorded. Finish is not intercepted.

Three of four live goals on 2026-12-24 finished without an impact map. The note is advice: the lead may finish without a map.
"""
from __future__ import annotations

from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from tests.prophet_agent.test_research_plan import GOAL, PLAN, Brain, _forget, store  # noqa: F401


def _run(store, brain):
    tools = {n: Tool(n, lambda args, key: {"ok": True}, idempotent=True) for n in ("web_research", "driver_map")}
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    return Runtime(store, owner="r1").run(mid, goal_program(GOAL, tools, brain, GoalConfig(max_iterations=6, research_plan=True)))


def test_a_finish_without_a_map_gets_one_reminder_and_may_finish_again(store):
    brain = Brain()
    out = _run(store, brain)
    assert out["result"]["status"] == "met"
    assert brain.asked.count("plan") == 1 and brain.asked.count("eval") == 1
    assert "driver_map" in brain.seen["plan"][0] and "none are recorded" in brain.seen["plan"][0]


def test_a_question_without_outside_factors_gets_no_reminder(store):
    brain = Brain({**PLAN, "outside_research": False})
    _run(store, brain)
    assert brain.asked.count("plan") == 1
