"""A run that has worked for its limit writes a partial answer from what it has.

Owner, 2026-12-30: comparison runs on the planner model took 3 to 4 hours and one still had no answer when stopped. After
90 minutes of working time the run now answers with what it holds; a follow-up question carries the work on."""
from __future__ import annotations

import itertools
import time

from fastapi.testclient import TestClient

from prophet_agent.api import service as service_module
from prophet_agent.api.app import create_app
from prophet_agent.api.service import ANSWER_AFTER_S, MissionService
from prophet_agent.runtime.goal import GoalConfig
from prophet_agent.runtime.runner import Tool


class SlowBrain:
    """Always has another step to take and never accepts the answer."""

    def __init__(self):
        self.n = itertools.count()

    def decide(self, messages, schema, name):
        time.sleep(0.25)
        if name == "plan":
            return {"action": "call_tool", "tool": "probe", "args": {"n": next(self.n)}, "rationale": "look further"}
        return {"verdict": "not_met", "reason": "not yet", "answer": "What was found so far."}


def _service(tmp_path, brain):
    probe = Tool("probe", lambda args, key: {"ok": True, "value": args["n"]}, idempotent=True)
    return MissionService(tmp_path / "m.sqlite", lambda: brain, {"probe": probe},
                          goal_cfg=GoalConfig(max_iterations=400, auto_delegate=False))


def _run(service, budget):
    mission_id = service.create("Find the values", budget=budget)
    service.start(mission_id)
    service.wait(mission_id, timeout=40)
    return service.snapshot(mission_id)


def test_the_run_answers_partially_once_the_limit_is_worked(tmp_path):
    snap = _run(_service(tmp_path, SlowBrain()), {"max_seconds": 30, "answer_after_s": 1})
    assert snap["status"] == "partial", snap["status"]
    assert "What was found so far." in snap["answer"]["answer"]
    codes = [r["code"] for r in snap["outcome"]["reasons"]]
    assert "answered_at_limit" in codes and "answered_now" not in codes
    assert any(e["kind"] == "mission.answer_at_limit" for e in snap["events"])


def test_the_limit_counts_working_time_across_parts(tmp_path):
    service = _service(tmp_path, SlowBrain())
    snap = _run(service, {"max_seconds": 1, "answer_after_s": 2.5})
    budget = service.store.mission(snap["id"])["budget"]
    assert snap["status"] == "partial", snap["status"]
    assert budget["auto_continued"] >= 2 and budget["worked_s"] >= 1.5


def test_a_new_run_carries_the_limit_unless_the_person_sets_it(tmp_path):
    service = _service(tmp_path, SlowBrain())
    assert service.store.mission(service.create("a"))["budget"]["answer_after_s"] == ANSWER_AFTER_S == 5400
    assert service.store.mission(service.create("b", budget={"answer_after_s": None}))["budget"]["answer_after_s"] is None


def test_a_side_question_carries_the_limit_too(tmp_path):
    service = _service(tmp_path, SlowBrain())
    parent = service.create("a", budget={"max_seconds": 30})
    side = service.create_side_mission(parent, "what about b", "k1")
    assert service.store.mission(side)["budget"]["answer_after_s"] == ANSWER_AFTER_S


# Live, 30 December 2026: notebook questions, which the console asks, had no limit; three runs worked past 100 minutes.
def test_a_notebook_question_carries_the_limit_and_answers_at_it(tmp_path, monkeypatch):
    service = _service(tmp_path, SlowBrain())
    nid = service.notebooks.create("Sales")["id"]
    first = service.create_turn(nid, "Find the values")
    assert service.store.mission(first)["budget"]["answer_after_s"] == ANSWER_AFTER_S
    service.store.set_status(first, "cancelled")

    monkeypatch.setattr(service_module, "ANSWER_AFTER_S", 1)
    turn = service.create_turn(nid, "Find the values again")
    service.start(turn)
    service.wait(turn, timeout=40)

    snap = service.snapshot(turn)
    assert snap["status"] == "partial", snap["status"]
    assert "answered_at_limit" in [r["code"] for r in snap["outcome"]["reasons"]]


# Owner, 30 December 2026: the panel loop runs its missions with no boundary; it asks for that on each question.
def test_a_question_can_be_sent_with_no_time_limit(tmp_path):
    service = _service(tmp_path, SlowBrain())
    client = TestClient(create_app(service))
    nid = service.notebooks.create("Sales")["id"]

    res = client.post(f"/api/notebooks/{nid}/turns", json={"goal": "Find the values", "time_limit": False})

    assert res.status_code == 201, res.text
    assert service.store.mission(res.json()["id"])["budget"]["answer_after_s"] is None
