"""A finish with checklist items open is the judge's to weigh (owner decision, 2026-12-22), and a resumed run takes the same path.

Round 3 (A5-04) refused such a finish in the run itself, twice, before the evaluator was asked. Kept from that round: a stored
finish replays without asking the brain, and a finish at a part boundary is judged the same way on resume.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store

GOAL = "forecast the daily sales for the next 30 days"


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "finish.sqlite")
    yield s
    s.close()


class Scripted:
    def __init__(self, plans, evals=()):
        self.plans, self.evals = list(plans), list(evals)
        self.calls = {"plan": 0, "eval": 0}

    def decide(self, messages, schema, name):
        self.calls[name] += 1
        queue = self.plans if name == "plan" else self.evals
        if not queue:
            raise AssertionError(f"brain asked for {name} but the script is exhausted")
        return queue.pop(0)


def finish(why="the work is done"):
    return {"action": "finish", "rationale": why}


def met(answer="ok"):
    return {"verdict": "met", "reason": "enough", "answer": answer}


def _inspect():
    return Tool("inspect_data", lambda args, key: {"ok": True, "columns": ["day", "sales"]}, idempotent=True)


def test_a_finish_with_checklist_items_open_goes_to_the_judge_with_what_is_open(store):
    """Owner decision, 2026-12-22: the checklist is advice. The harness no longer refuses the finish itself; the judge is asked
    at once, reads what is still open, and decides whether the work is good enough."""
    seen = []

    class Reads(Scripted):
        def decide(self, messages, schema, name):
            if name == "eval":
                seen.append(messages[-1]["content"])
            return super().decide(messages, schema, name)

    brain = Reads([finish()], [met()])
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    out = Runtime(store, owner="r1").run(mid, goal_program(GOAL, {"inspect_data": _inspect()}, brain, GoalConfig(max_iterations=10)))
    assert not [h for h in out["result"]["evidence"] if h.get("kind") == "finish_refused"]
    assert brain.calls["eval"] >= 1 and "inspect the data" in seen[0]


def test_a_resumed_run_refuses_the_same_finish_without_asking_the_brain(store):
    brain = Scripted([finish(), finish(), finish()], [met()])
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    first = Runtime(store, owner="r1").run(mid, goal_program(GOAL, {"inspect_data": _inspect()}, brain,
                                                             GoalConfig(max_iterations=10)))

    class Silent:
        def decide(self, messages, schema, name):
            raise AssertionError(f"a resumed run asked for {name}")

    again = Runtime(store, owner="r2").run(mid, goal_program(GOAL, {"inspect_data": _inspect()}, Silent(),
                                                             GoalConfig(max_iterations=10)))
    assert again["result"]["evidence"] == first["result"]["evidence"]


def test_a_finish_at_a_part_boundary_is_judged_the_same_way_on_resume(store):
    # Live evidence (api test_a_checkpointed..., 2026-11-22): part 1 ended on a finish that was the part's last step, so the
    # evaluator ran. On resume the same step was no longer the last of the run and the gate refused it, so the replay
    # asked for a plan where the ledger held an eval ("replay diverged at step 2"). A part boundary is stable across parts.
    brain = Scripted([finish(), finish()], [{"verdict": "not_met", "reason": "need more"}, met("done")])
    mid = store.create_mission(GOAL, {"max_tool_calls": 20})
    Runtime(store, owner="r1").run(mid, goal_program(GOAL, {"inspect_data": _inspect()}, brain,
                                                     GoalConfig(max_iterations=1, segment=0)))
    again = Runtime(store, owner="r2").run(mid, goal_program(GOAL, {"inspect_data": _inspect()}, brain,
                                                             GoalConfig(max_iterations=1, segment=1)))
    assert again["status"] != "failed", again.get("error")
    assert again["result"]["status"] == "met"
    assert brain.calls["eval"] == 2, "each part's boundary finish is judged once, and the resume replays it"
