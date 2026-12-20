"""Audit 2026-12-20 (planner v44 round): the panel stopped answering after MAX_ANSWERS and left the mission waiting_user with no
reason recorded (SPX and AURATE). The panel must cancel a mission it can no longer answer and record why."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _panel():
    path = Path(__file__).resolve().parents[2] / "scripts" / "workflows" / "research_panel.py"
    spec = importlib.util.spec_from_file_location("research_panel_for_cap_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_mission_that_keeps_asking_is_cancelled_and_the_reason_is_recorded(tmp_path, monkeypatch):
    rp = _panel()
    monkeypatch.setattr(rp, "POLL_SECONDS", 0)
    calls = []
    counter = {"n": 0}

    def fake_call(method, path, body=None, **kw):
        calls.append((method, path))
        if path == "/api/notebooks":
            return {"id": "nb1"}
        if path.endswith("/turns"):
            return {"id": "t1"}
        if path.startswith("/api/missions/t1") and method == "GET":
            counter["n"] += 1
            return {"status": "waiting_user", "questions": [{
                "id": f"q{counter['n']}",
                "questions": [{"header": "H", "question": "Which?", "options": [{"label": "A"}, {"label": "B"}]}]}]}
        return {}

    monkeypatch.setattr(rp, "call", fake_call)
    rec = rp.run_one("EPL", tmp_path)
    assert rec["auto_answer_rounds"] == rp.MAX_ANSWERS
    assert ("POST", "/api/missions/t1/cancel") in calls, "a mission the panel cannot answer is cancelled, not left waiting"
    assert "answer" in str(rec.get("stopped", "")).lower(), rec.get("stopped")


def test_the_answer_cap_is_high_enough_for_a_mission_with_several_question_rounds():
    rp = _panel()
    assert rp.MAX_ANSWERS >= 8
