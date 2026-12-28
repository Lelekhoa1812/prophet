"""A stall must not hand the next checklist item to a harness-started analyst.

Architecture section 13: the model plans and code starts no research lane. After a repeated step the planner is told the
result already exists and, on a NimBrain, the next model in the chain is tried. Code does not choose the next step.
"""
import pytest

from prophet_agent.runtime.goal import GoalConfig, _harness_plan, goal_program
from prophet_agent.runtime.runner import Runtime
from prophet_agent.runtime.store import Store
from tests.prophet_agent.test_goal_loop import _tool
from tests.prophet_agent.test_harness_delegation import FLAT, TOOLS
from tests.prophet_agent.test_subagents import KeyedBrain


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "m.sqlite")
    yield s
    s.close()


def test_a_stuck_checklist_item_is_not_handed_to_a_fresh_analyst():
    plan = _harness_plan("Forecast daily sales", [FLAT], TOOLS, stuck=("analysis ledger: at least 4 stages", True))
    assert plan is None or not str(plan.get("auto", "")).startswith("stuck:")


def test_the_first_stall_leaves_the_next_step_to_the_planner(store):
    same = {"action": "call_tool", "tool": "sandbox_python", "args": {"code": "print(1)"}, "rationale": "again"}
    cell = _tool("sandbox_python", lambda a, k: {"ok": True, "run_id": "a" * 32, "stdout": "1", "outputs": []})
    tools = {"sandbox_python": cell, "inspect_data": _tool("inspect_data")}
    brain = KeyedBrain([same] * 30, {})
    goal = "Forecast daily sales for the next 14 days"
    mid = store.create_mission(goal, {})
    out = Runtime(store).run(mid, goal_program(goal, tools, brain, GoalConfig(max_iterations=30, stall_window=4)))
    ev = out["result"]["evidence"]
    assert not any(h.get("kind") == "stall_rescue" for h in ev)
    assert not any(h.get("kind") == "subagent" and str(h.get("auto", "")).startswith("stuck:") for h in ev)
    assert out["result"]["status"] in ("partial", "stalled")
