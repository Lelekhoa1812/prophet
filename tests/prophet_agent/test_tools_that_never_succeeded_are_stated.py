"""A sub-agent's report states the tools whose every call failed.

Motivation vs Logic
Motivation (panel round 20270101-010427, GOLD): a sub-agent wrote that its forecast_report "completed successfully" and had
built the forecast pack; all three of its calls had failed. The lead searched for files that did not exist and stalled.
Logic: the run record is certain about this, so it is written under the report. A tool with one good call is not named.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime.goal import GoalConfig, _one_agent
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

REPORT = "The forecast pack was built."
MET = {"verdict": "met", "answer": REPORT, "reason": "done", "findings": [], "figures": []}


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "failed.sqlite")
    yield s
    s.close()


class Queue:
    def __init__(self, plans):
        self.plans, self.evals = list(plans), [MET] * 8

    def decide(self, messages, schema, name):
        return (self.plans if name == "plan" else self.evals).pop(0)


def _run(store, results):
    queue = list(results)

    def fn(args, key):
        out = queue.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    tools = {"a": Tool("a", fn, idempotent=True)}
    calls = [{"action": "call_tool", "tool": "a", "args": {"n": i}, "rationale": "try"} for i in range(len(results))]
    brain = Queue([*calls, *[{"action": "finish", "rationale": "done"}] * 8])
    seen = {}

    def program(ctx):
        seen["obs"] = _one_agent(ctx, brain, {"agent_type": "general", "task": "build the pack"}, 1, tools,
                                 GoalConfig(max_iterations=10, tool_budget=6), "", [])
        return {"status": "done"}

    mid = store.create_mission("build the pack", {"max_tool_calls": 6, "max_seconds": 900})
    Runtime(store, owner="p1").run(mid, program)
    return seen["obs"]


def test_a_tool_that_never_succeeded_is_named_under_the_report(store):
    obs = _run(store, [ValueError("out/gold.csv is not valid JSON"), ValueError("9 covariates; the limit is 8")])
    assert REPORT in obs["answer"]
    assert "every call this sub-agent made to a failed (2 calls; last error: 9 covariates; the limit is 8)" in obs["answer"], obs["answer"]


def test_a_tool_that_succeeded_once_is_not_named(store):
    obs = _run(store, [ValueError("bad input"), {"ok": True}])
    assert "failed (" not in obs["answer"], obs["answer"]
