"""Fixes from the local API audit of 2026-12-23 (audit2/api.md, F-05 to F-13 and the suggestions GET).

Each test names its finding. The quick forecasts are written straight to the table, so no planner or model is needed.
"""
from __future__ import annotations

import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from prophet_agent.api import app as app_module
from prophet_agent.api import chat_features
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("PROPHET_CONSOLE_DEV", raising=False)
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    yield client, service
    service.close()


def _mission(service, mid, status="completed", lease_owner=None, lease_until=0.0, budget="{}", answer=None):
    now = time.time()
    with service.store.lock:
        service.store.conn.execute(
            "INSERT INTO missions (id, goal, status, budget_json, created, updated, lease_owner, lease_until, answer_json) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (mid, f"goal {mid}", status, budget, now, now, lease_owner, lease_until, answer))
    return mid


# F-05: bad input answers 4xx in the detail shape, not a plain-text 500.

def test_a_non_numeric_vllm_context_length_is_a_422_not_a_500(env):
    client, _ = env
    r = client.post("/api/local/vllm/serve", json={"model": "Qwen/Qwen3-8B", "max_model_len": "abc"})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str)


def test_an_artifact_name_with_a_nul_byte_is_a_404_not_a_500(env, tmp_path, monkeypatch):
    client, _ = env
    monkeypatch.setattr(app_module, "SANDBOX_ROOT", tmp_path / "sandbox")
    run = "0" * 32
    (tmp_path / "sandbox" / run / "out").mkdir(parents=True)
    r = client.get(f"/api/artifacts/{run}/page.html%00.png")
    assert r.status_code == 404


def test_an_unexpected_error_answers_json_500_not_plain_text(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    app = create_app(service)

    @app.get("/api/_boom_for_test")
    def boom() -> dict:
        raise RuntimeError("boom")

    app.router.routes.insert(0, app.router.routes.pop())      # ahead of the built page, which answers every other path when it is there
    try:
        client = TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
        r = client.get("/api/_boom_for_test")
        assert r.status_code == 500
        assert r.headers["content-type"].startswith("application/json")
        assert isinstance(r.json()["detail"], str)
    finally:
        service.close()


# F-06: the audit export refuses a non-time and says when its row cap was reached.

@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
def test_a_non_finite_since_is_refused(env, value):
    client, _ = env
    r = client.get("/api/audit/events", params={"since": value})
    assert r.status_code == 422


def test_the_audit_export_says_when_its_row_cap_cut_the_rows(env):
    client, service = env
    _mission(service, "a1")
    with service.store.lock:
        for i in range(3):
            service.store.conn.execute("INSERT INTO events (mission_id, kind, payload_json, ts) VALUES (?,?,?,?)",
                                       ("a1", "step", "{}", time.time() + i))
    cut = client.get("/api/audit/events", params={"limit": 1}).json()
    assert cut["count"] == 1 and cut["truncated"] is True and cut["limit"] == 1
    whole = client.get("/api/audit/events", params={"limit": 50}).json()
    assert whole["count"] == 3 and whole["truncated"] is False


# F-07: resume racing a delete is a 404, and delete waits for a runtime thread that is still alive.

def test_resume_after_the_mission_was_deleted_is_a_404_not_a_500(env, monkeypatch):
    client, service = env
    _mission(service, "r1", status="interrupted")

    def gone(mission_id):
        raise KeyError(mission_id)

    monkeypatch.setattr(service, "start", gone)
    assert client.post("/api/missions/r1/resume").status_code == 404


def test_delete_refuses_while_a_worker_thread_for_the_mission_is_alive(env):
    client, service = env
    _mission(service, "d1", status="interrupted")
    gate = threading.Event()
    worker = threading.Thread(target=gate.wait, args=(10,), daemon=True)
    worker.start()
    service._threads["d1"] = worker
    try:
        r = client.delete("/api/missions/d1")
        assert r.status_code == 409
        assert "still running" in r.json()["detail"]
        assert service.store.mission("d1")["status"] == "interrupted"
    finally:
        gate.set()
        worker.join(5)


# F-08: the run-status check and the note insert happen under one lock, so a run cannot end between them.

def test_a_note_is_checked_and_written_while_the_store_lock_is_held(env, monkeypatch):
    client, service = env
    _mission(service, "n1", status="running")
    from prophet_agent.runtime import notes
    seen = {}
    real_add = notes.add

    def probe(store, mission_id, text):
        seen["held"] = store.lock._is_owned()
        return real_add(store, mission_id, text)

    monkeypatch.setattr(notes, "add", probe)
    r = client.post("/api/missions/n1/notes", json={"text": "check the holiday weeks"})
    assert r.status_code == 201
    assert seen["held"] is True


# F-09: clear-data is refused while any runtime holds a live lease, even when no status says it is running.

def test_clear_data_is_refused_while_a_runtime_holds_a_live_lease(env):
    client, service = env
    _mission(service, "c1", status="completed", lease_owner="runtime-x", lease_until=time.time() + 600)
    r = client.post("/api/settings/clear-data", json={"confirm": "delete all data"})
    assert r.status_code == 409
    assert service.store.mission("c1")["status"] == "completed"


def test_clear_data_ignores_an_expired_lease(env):
    client, service = env
    _mission(service, "c2", status="completed", lease_owner="runtime-y", lease_until=time.time() - 60)
    r = client.post("/api/settings/clear-data", json={"confirm": "delete all data"})
    assert r.status_code == 200


# F-11: nosniff on every response, so a served file is not sniffed into another type.

def test_every_response_says_nosniff(env):
    client, _ = env
    assert client.get("/api/health").headers["x-content-type-options"] == "nosniff"


def test_an_artifact_file_is_served_with_nosniff(env, tmp_path, monkeypatch):
    client, _ = env
    monkeypatch.setattr(app_module, "SANDBOX_ROOT", tmp_path / "sandbox")
    run = "1" * 32
    out = tmp_path / "sandbox" / run / "out"
    out.mkdir(parents=True)
    (out / "page.html").write_text("<p>hi</p>")
    r = client.get(f"/api/artifacts/{run}/page.html")
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"


# F-12: a forecast that has not started says so, rather than "still running".

def test_deleting_a_forecast_that_never_started_says_it_has_not_started(env):
    client, service = env
    _mission(service, "s1", status="created")
    r = client.delete("/api/missions/s1")
    assert r.status_code == 409
    assert "not started" in r.json()["detail"] and "cancel" in r.json()["detail"]


# F-13: a blank name is a 422, the same class as an over-long one.

def test_a_blank_title_is_a_422(env):
    client, service = env
    _mission(service, "t1")
    r = client.patch("/api/missions/t1", json={"title": "   "})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str)


# Suggestions: a GET never starts a paid model call once the token budget is used up (audit F-03 gate).

def test_suggestions_do_not_start_a_model_call_when_the_budget_is_spent(env, monkeypatch):
    client, service = env
    _mission(service, "g1", answer='{"text": "The answer is 42 units next quarter."}')
    calls = []
    monkeypatch.setattr(chat_features.Suggestions, "_propose", lambda self, key, mission: calls.append(key))
    monkeypatch.setattr(app_module, "_suggestions_may_spend", lambda: False)
    r = client.get("/api/missions/g1/suggestions").json()
    assert r["pending"] is False and r["source"] == "rules"
    assert calls == []


def test_the_spend_check_refuses_when_every_planner_model_is_over_budget(monkeypatch):
    from prophet_agent.nim import transport
    from prophet_agent.settings import Settings

    monkeypatch.setattr(Settings, "planner_choice", lambda self: ("nim", ["model-a", "model-b"]))
    monkeypatch.setattr(transport, "_budget_gate", lambda: (lambda model: f"{model} over budget"))
    assert app_module._suggestions_may_spend() is False


def test_the_spend_check_allows_a_call_when_one_planner_model_has_budget(monkeypatch):
    from prophet_agent.nim import transport
    from prophet_agent.settings import Settings

    monkeypatch.setattr(Settings, "planner_choice", lambda self: ("nim", ["model-a", "model-b"]))
    monkeypatch.setattr(transport, "_budget_gate", lambda: (lambda model: None if model == "model-b" else "over"))
    assert app_module._suggestions_may_spend() is True


def test_the_settings_view_reports_the_database_size_in_bytes(env):
    """The console reads GET /api/settings, so the size of the mission database (file plus write-ahead log) is there."""
    client, service = env
    _mission(service, "size1")
    body = client.get("/api/settings").json()
    assert isinstance(body["database_bytes"], int) and body["database_bytes"] > 0
    import os
    expected = os.path.getsize(service.store.path) + (
        os.path.getsize(f"{service.store.path}-wal") if os.path.exists(f"{service.store.path}-wal") else 0)
    assert body["database_bytes"] == expected
