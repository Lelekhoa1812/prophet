"""A sub-agent's report states the files it was asked to make that no call made.

Motivation vs Logic
Motivation (panel round 20270101-101614, EPL): a sub-agent reported a finished projection with projection_results.json and
projection_chart.png. The calls that would have written them had failed. The lead repeated it in the answer.
Logic: which files a call wrote is in the run record. Only a file the task asks for is named, and one any call wrote is not.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime.goal import GoalConfig, _one_agent
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

REPORT = "The projection was completed."
MET = {"verdict": "met", "answer": REPORT, "reason": "done", "findings": [], "figures": []}
TASK = ("Run the projection from standings.json. Output: projection_results.json with median points. Also produce "
        "projection_chart.png showing points paths. Document all assumptions.")


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "files.sqlite")
    yield s
    s.close()


class Queue:
    def __init__(self, plans):
        self.plans, self.evals = list(plans), [MET] * 8

    def decide(self, messages, schema, name):
        return (self.plans if name == "plan" else self.evals).pop(0)


def _run(store, outputs, task=TASK, history=()):
    tools = {"a": Tool("a", lambda args, key: {"ok": True, "run_id": "r1", "outputs": list(outputs)}, idempotent=True)}
    brain = Queue([{"action": "call_tool", "tool": "a", "args": {}, "rationale": "try"},
                   *[{"action": "finish", "rationale": "done"}] * 8])
    seen = {}

    def program(ctx):
        seen["obs"] = _one_agent(ctx, brain, {"agent_type": "general", "task": task}, 1, tools,
                                 GoalConfig(max_iterations=10, tool_budget=6), "", list(history))
        return {"status": "done"}

    mid = store.create_mission("project the table", {"max_tool_calls": 6, "max_seconds": 900})
    Runtime(store, owner="p1").run(mid, program)
    return seen["obs"]["answer"]


def test_requested_files_no_call_made_are_named(store):
    answer = _run(store, ["out/assumptions.json (12 bytes)"])
    assert REPORT in answer
    assert "asked to make projection_results.json, projection_chart.png, and no call made them" in answer, answer


def test_a_file_a_call_made_is_not_named(store):
    answer = _run(store, ["out/projection_results.json (12 bytes)", "out/projection_chart.png (9 bytes)"])
    assert "no call made" not in answer, answer


def test_only_the_missing_one_is_named(store):
    answer = _run(store, ["out/projection_results.json (12 bytes)"])
    assert "asked to make projection_chart.png, and no call made it" in answer, answer


def test_a_file_the_task_only_reads_is_not_named(store):
    answer = _run(store, [], task="Read out/standings.json and the saved fixtures.csv, then summarise the table.")
    assert "no call made" not in answer, answer


def test_the_saved_to_form_is_read(store):
    answer = _run(store, [], task="Deliver projection_results.json and projection_chart.png saved to out/.")
    assert "projection_results.json, projection_chart.png" in answer, answer


def test_a_file_an_earlier_agent_made_is_not_named(store):
    made = {"kind": "subagent", "agent_id": "a1", "evidence": [
        {"kind": "tool", "tool": "a", "args": {}, "result": {"ok": True, "outputs": [
            "out/projection_results.json (12 bytes)", "out/projection_chart.png (9 bytes)"]}}]}
    answer = _run(store, [], history=[made])
    assert "no call made" not in answer, answer
