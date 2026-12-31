"""A forecast answered without TimesFM says so (owner, 31 December 2026).

Motivation (AUD/USD run, 2026-12-31): the run reached its time limit without calling any TimesFM tool, delivered a random walk
it wrote in a code cell, and nothing in the answer said TimesFM had not been run. A fixed line written by code; nothing blocks.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import answer_facts
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from tests.prophet_agent.test_research_plan import GOAL, PLAN, SHARE, Brain, store  # noqa: F401


def call(tool, ok=True):
    return {"kind": "tool", "tool": tool, "args": {}, **({"result": {"ok": True}} if ok else {"error": "failed"})}


def test_code_figures_are_named_as_the_runs_own():
    line = answer_facts.timesfm_not_run([call("sandbox_python")])
    assert line == ("TimesFM was not run for this answer: any forecast figures here come from the run's own code or the "
                    "model's judgement.")


def test_without_code_nothing_is_said_about_code():
    assert answer_facts.timesfm_not_run([call("web_search")]) == "TimesFM was not run for this answer."
    assert answer_facts.timesfm_not_run([call("sandbox_python", ok=False)]) == "TimesFM was not run for this answer."


def test_a_call_that_failed_is_not_called_unrun():
    line = answer_facts.timesfm_not_run([call("timesfm_forecast", ok=False)])
    assert line and line.startswith("TimesFM gave no result for this answer")


@pytest.mark.parametrize("tool", ["timesfm_forecast", "forecast_report", "backtest_series", "panel_backtest",
                                  "calibrate_intervals", "control_lab", "driver_scan", "simulate_season"])
def test_nothing_is_said_when_a_forecaster_ran_even_in_a_sub_agent(tool):
    assert answer_facts.timesfm_not_run([call(tool)]) is None
    assert answer_facts.timesfm_not_run([{"kind": "subagent", "evidence": [call(tool)]}]) is None


@pytest.mark.parametrize("plan,said", [(SHARE, True), (PLAN, False)])
def test_the_delivered_answer_of_a_forecast_question_carries_the_line(store, plan, said):
    class Planned(Brain):
        def decide(self, messages, schema, name):
            if name == "research_plan":
                return plan
            return super().decide(messages, schema, name)

    tools = {n: Tool(n, lambda args, key: {"ok": True}, idempotent=True) for n in ("web_research", "driver_map")}
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    out = Runtime(store, owner="r1").run(mid, goal_program(GOAL, tools, Planned(), GoalConfig(max_iterations=6, research_plan=True)))
    assert ("TimesFM was not run for this answer" in out["result"]["answer"]) is said, out["result"]["answer"]
