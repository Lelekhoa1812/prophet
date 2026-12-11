"""Gap analysis 2026-12-11: chat API defects D1 to D4, D11 and D12."""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from prophet_agent.api import chat_features as chat
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


def _client(tmp_path, ask=None):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    service.suggestions = chat.Suggestions(ask_model=ask or (lambda _t: None), use_model=ask is not None)
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _tool(service, mid, step, tool, result):
    with service.store.lock, service.store.conn:
        service.store.conn.execute(
            "INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, updated) "
            "VALUES (?, ?, ?, ?, '{}', 'done', ?, ?)", (f"{mid}:{step}", mid, step, tool, json.dumps(result), time.time()))


def test_artifacts_of_an_unknown_mission_are_404(tmp_path):
    client, _ = _client(tmp_path)
    assert client.get("/api/missions/nope/artifacts").status_code == 404


def test_suggestions_are_not_made_for_a_run_waiting_on_the_person_and_a_rename_costs_no_call(tmp_path):
    calls = []
    sugg = chat.Suggestions(ask_model=lambda t: calls.append(t) or None, use_model=True)
    waiting = {"id": "m1", "status": "waiting_user", "goal": "g", "answer": {"answer": "draft"}, "updated": 1.0}
    assert sugg.get(waiting) == {"suggestions": [], "source": "none", "pending": False}
    done = {**waiting, "status": "completed", "answer": {"answer": "The rate is 4.85%."}}
    sugg.get(done)
    sugg.get({**done, "updated": 99.0})             # renamed or pinned: the same answer
    time.sleep(0.2)
    assert len(calls) == 1


def test_the_suggestion_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(chat, "SUGGESTION_CACHE_MAX", 3)
    sugg = chat.Suggestions(use_model=False)
    for i in range(10):
        sugg.get({"id": f"m{i}", "status": "completed", "goal": "g", "answer": {"answer": f"answer {i}"}})
    assert len(sugg._cache) == 3


def test_needs_you_lists_paused_and_budget_runs_with_their_reason(tmp_path):
    from prophet_agent.runtime.store import Store
    store = Store(str(tmp_path / "t.sqlite"))
    q = store.create_mission("which horizon?", {})
    store.set_status(q, "waiting_user")
    p = store.create_mission("paused", {})
    store.set_status(p, "checkpoint")
    b = store.create_mission("budget", {})
    store.set_status(b, "budget_exhausted")
    done = store.create_mission("done", {})
    store.set_status(done, "completed")
    got = {r["id"]: r["reason"] for r in chat.needs_you(store)}
    assert got == {q: "question", p: "paused", b: "budget"}


def test_the_mission_list_pages(tmp_path):
    client, service = _client(tmp_path)
    ids = [service.store.create_mission(f"forecast {i}", {}) for i in range(25)]
    first = client.get("/api/missions").json()
    assert len(first) == 25, "the default page holds more than the old 20"
    page = client.get("/api/missions", params={"limit": 10, "offset": 20}).json()
    assert len(page) == 5 and set(r["id"] for r in page) <= set(ids)
    assert len(client.get("/api/missions", params={"limit": 100000}).json()) == 25


def test_the_markdown_export_lists_the_files_with_their_digests(tmp_path):
    client, service = _client(tmp_path)
    mid = service.store.create_mission("Forecast gold", {})
    service.store.set_answer(mid, {"answer": "Gold ends near 4,400.", "status": "completed"})
    _tool(service, mid, 1, "sandbox_python", {"run_id": "r1", "outputs": [{"path": "out/fan.png", "sha256": "abc123"}]})
    _tool(service, mid, 2, "forecast_report", {"run_id": "r2", "files": [{"path": "out/report.pdf"}]})
    _, text = chat.mission_markdown(service.store, mid)
    assert "## Files" in text and "r1/out/fan.png (sha256 abc123)" in text and "r2/out/report.pdf (no digest recorded)" in text
