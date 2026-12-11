"""Gap analysis 2026-12-11: a stop keeps what the run had, labelled, instead of discarding it."""
from __future__ import annotations

import threading
import time

from prophet_agent.api.service import MissionService
from prophet_agent.nim.errors import NotConfigured
from prophet_agent.tools import default_tools


def _no_planner(*args, **kwargs):
    raise NotConfigured("no planner for this test")


def _writing_program(entered, gate, draft):
    def program(ctx):
        def write(c):
            ctx.store.set_draft(ctx.mission_id, draft)
            entered.set()
            gate.wait(10)
            return "written"
        ctx.step("write", write)
        ctx.step("next", lambda c: "after")       # the stop is checked before this step
        return {"status": "met", "answer": "never reached"}
    return program


def _run_and_stop(tmp_path, draft):
    entered, gate = threading.Event(), threading.Event()
    svc = MissionService(tmp_path / "s.sqlite", _no_planner, {})
    svc._build_program = lambda mission: _writing_program(entered, gate, draft)
    mid = svc.store.create_mission("long run", {"max_tool_calls": 5, "max_seconds": 60})
    svc.start(mid)
    assert entered.wait(10)
    assert svc.cancel(mid) == "cancelling"
    gate.set()
    svc.wait(mid, 10)
    return svc.store.mission(mid)


def test_a_stopped_run_keeps_the_draft_it_was_writing_labelled(tmp_path):
    m = _run_and_stop(tmp_path, "Gold is likely to end the quarter near")
    assert m["status"] == "cancelled"
    assert m["answer"] == {"status": "cancelled", "stopped": True, "kept": "draft",
                           "answer": "Gold is likely to end the quarter near"}


def test_a_stopped_run_with_no_draft_keeps_no_answer(tmp_path):
    m = _run_and_stop(tmp_path, "")
    assert m["status"] == "cancelled" and not m["answer"]


def test_a_quick_answer_finished_as_stop_was_pressed_is_kept_labelled(tmp_path):
    from tests.prophet_agent.test_quick_answer import RESEARCH
    service = MissionService(tmp_path / "q.sqlite", lambda model=None: None, default_tools())
    mid = service.create_quick("What is the gold price today?")

    def ask_then_stop(model):
        def ask(prompt):
            assert service.cancel(mid) == "cancelling"
            return "Gold settled at $4,212.40 an ounce [1]."
        return ask

    service.quick_ask = ask_then_stop
    service.quick_research = lambda q, key: RESEARCH
    service.start(mid)
    for _ in range(100):
        if service.store.mission(mid)["status"] == "cancelled":
            break
        time.sleep(0.05)
    m = service.store.mission(mid)
    assert m["status"] == "cancelled"
    assert m["answer"]["stopped"] is True and m["answer"]["kept"] == "finished" and "4,212.40" in m["answer"]["answer"]


def test_no_follow_ups_are_suggested_from_a_stopped_draft():
    from prophet_agent.api import chat_features as chat
    sugg = chat.Suggestions(use_model=False)
    m = {"id": "m1", "status": "cancelled", "goal": "Forecast gold",
         "answer": {"status": "cancelled", "stopped": True, "kept": "draft", "answer": "Gold is likely to"}}
    assert sugg.get(m)["suggestions"] == []
