"""Running-mission limit and Idempotency-Key (round 7, items 3 and 4).

The limit: PROPHET_MAX_RUNNING (default 6) missions may run at once. A start beyond it answers 429 with Retry-After, and no
mission row is left behind. Idempotency-Key: a repeat of a POST notebook turn or POST mission with the same key and body
returns the first mission and starts nothing; the same key with another body is 409. Keys are stored in the SQLite file, so
they survive a restart.
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


class _Blocker:
    """A planner that holds its run until the gate opens, so the mission stays running."""

    def __init__(self, gate):
        self.gate = gate

    def decide(self, messages, schema, name):
        self.gate.wait(10)
        raise RuntimeError("released by the test")


@pytest.fixture()
def gate():
    g = threading.Event()
    yield g
    g.set()


@pytest.fixture()
def env(tmp_path, gate, monkeypatch):
    monkeypatch.delenv("PROPHET_MAX_RUNNING", raising=False)
    service = MissionService(tmp_path / "api.sqlite", lambda: _Blocker(gate), default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    yield client, service
    gate.set()
    for mid in list(service._threads):
        service.wait(mid, timeout=5)
    service.close()


def _goal(i):
    return {"goal": f"forecast the regional demand number {i}"}


def test_six_missions_run_at_once_by_default_and_the_seventh_is_refused(env):
    client, service = env
    for i in range(6):
        assert client.post("/api/missions", json=_goal(i)).status_code == 201
    before = len(service.list(limit=500))
    r = client.post("/api/missions", json=_goal(99))
    assert r.status_code == 429
    assert r.headers.get("retry-after")
    assert isinstance(r.json()["detail"], str)
    assert len(service.list(limit=500)) == before      # no created-but-never-started mission


def test_the_limit_comes_from_the_environment(env, monkeypatch):
    client, _ = env
    monkeypatch.setenv("PROPHET_MAX_RUNNING", "2")
    assert client.post("/api/missions", json=_goal(1)).status_code == 201
    assert client.post("/api/missions", json=_goal(2)).status_code == 201
    assert client.post("/api/missions", json=_goal(3)).status_code == 429


def test_a_bad_limit_in_the_environment_falls_back_to_six(env, monkeypatch):
    client, _ = env
    monkeypatch.setenv("PROPHET_MAX_RUNNING", "many")
    for i in range(6):
        assert client.post("/api/missions", json=_goal(i)).status_code == 201
    assert client.post("/api/missions", json=_goal(7)).status_code == 429


def test_a_quick_answer_beyond_the_limit_is_refused_too(env, monkeypatch):
    client, _ = env
    monkeypatch.setenv("PROPHET_MAX_RUNNING", "1")
    assert client.post("/api/missions", json=_goal(1)).status_code == 201
    r = client.post("/api/quick-answers", json={"goal": "what is the cash rate today"})
    assert r.status_code == 429


def test_a_resume_beyond_the_limit_is_refused_and_the_mission_stays_interrupted(env, monkeypatch, gate):
    client, service = env
    mid = client.post("/api/missions", json=_goal(1)).json()["id"]
    gate.set()                                   # let the first run finish, so it is not running
    service.wait(mid, timeout=5)
    service.store.set_status(mid, "interrupted")
    gate.clear()                                 # the next run holds, so the limit is reached
    monkeypatch.setenv("PROPHET_MAX_RUNNING", "1")
    assert client.post("/api/missions", json=_goal(2)).status_code == 201
    r = client.post(f"/api/missions/{mid}/resume")
    assert r.status_code == 429
    assert service.store.mission(mid)["status"] == "interrupted"


def test_four_concurrent_runs_for_the_panel_loop_are_admitted(env):
    client, _ = env
    codes = [client.post("/api/missions", json=_goal(i)).status_code for i in range(4)]
    assert codes == [201, 201, 201, 201]


# -- Idempotency-Key -----------------------------------------------------------------------------------------------------

def _post_mission(client, key, body):
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post("/api/missions", json=body, headers=headers)


def test_a_repeat_mission_with_the_same_key_and_body_returns_the_first(env):
    client, service = env
    first = _post_mission(client, "k-mission-1", _goal(1))
    again = _post_mission(client, "k-mission-1", _goal(1))
    assert first.status_code == 201 and again.status_code == 201
    assert again.json() == first.json()
    assert len(service.list(limit=500)) == 1


def test_the_same_key_with_another_body_is_a_conflict(env):
    client, service = env
    _post_mission(client, "k-mission-2", _goal(1))
    r = _post_mission(client, "k-mission-2", _goal(2))
    assert r.status_code == 409
    assert isinstance(r.json()["detail"], str)
    assert len(service.list(limit=500)) == 1


def test_a_request_without_a_key_is_not_deduplicated(env):
    client, service = env
    _post_mission(client, None, _goal(1))
    _post_mission(client, None, _goal(1))
    assert len(service.list(limit=500)) == 2


def test_a_refused_first_request_does_not_bind_its_key(env, monkeypatch):
    client, service = env
    monkeypatch.setenv("PROPHET_MAX_RUNNING", "1")
    assert client.post("/api/missions", json=_goal(0)).status_code == 201     # one run holds the only slot
    assert _post_mission(client, "k-refused", _goal(1)).status_code == 429
    monkeypatch.setenv("PROPHET_MAX_RUNNING", "6")
    assert _post_mission(client, "k-refused", _goal(1)).status_code == 201


def test_the_key_survives_a_restart(tmp_path, gate, monkeypatch):
    monkeypatch.delenv("PROPHET_MAX_RUNNING", raising=False)
    db = tmp_path / "restart.sqlite"
    s1 = MissionService(db, lambda: _Blocker(gate), default_tools())
    c1 = TestClient(create_app(s1), base_url="http://127.0.0.1:8000")
    first = _post_mission(c1, "k-restart", _goal(1)).json()
    s1.close()
    s2 = MissionService(db, lambda: _Blocker(gate), default_tools())
    try:
        c2 = TestClient(create_app(s2), base_url="http://127.0.0.1:8000")
        again = _post_mission(c2, "k-restart", _goal(1))
        assert again.status_code == 201 and again.json() == first
        assert len(s2.list(limit=500)) == 1
    finally:
        gate.set()
        for mid in list(s2._threads):
            s2.wait(mid, timeout=5)
        s2.close()


def test_a_repeat_notebook_turn_with_the_same_key_returns_the_first(env):
    client, service = env
    nid = client.post("/api/notebooks", json={"title": "idem"}).json()["id"]
    body = {"goal": "forecast the next quarter of sales"}
    first = client.post(f"/api/notebooks/{nid}/turns", json=body, headers={"Idempotency-Key": "k-turn-1"})
    again = client.post(f"/api/notebooks/{nid}/turns", json=body, headers={"Idempotency-Key": "k-turn-1"})
    assert first.status_code == 201 and again.json() == first.json()
    assert len(service.notebooks.turns(nid)) == 1


def test_the_same_turn_key_in_another_notebook_is_a_different_request(env):
    client, service = env
    a = client.post("/api/notebooks", json={"title": "a"}).json()["id"]
    b = client.post("/api/notebooks", json={"title": "b"}).json()["id"]
    body = {"goal": "forecast the next quarter of sales"}
    client.post(f"/api/notebooks/{a}/turns", json=body, headers={"Idempotency-Key": "shared"})
    r = client.post(f"/api/notebooks/{b}/turns", json=body, headers={"Idempotency-Key": "shared"})
    assert r.status_code == 201
    assert len(service.notebooks.turns(b)) == 1


def test_an_overlong_key_is_refused_with_a_string_detail(env):
    client, _ = env
    r = _post_mission(client, "x" * 201, _goal(1))
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


# Audit F-04: the two quick-answer POSTs start a web search and a model call, so a retry must not repeat them.

def test_a_repeat_quick_answer_with_the_same_key_returns_the_first(env):
    client, service = env
    body = {"goal": "what is the cash rate today"}
    first = client.post("/api/quick-answers", json=body, headers={"Idempotency-Key": "k-quick-1"})
    again = client.post("/api/quick-answers", json=body, headers={"Idempotency-Key": "k-quick-1"})
    assert first.status_code == 201 and again.status_code == 201
    assert again.json() == first.json()
    assert len(service.list(limit=500)) == 1


def test_the_same_quick_answer_key_with_another_body_is_a_conflict(env):
    client, service = env
    client.post("/api/quick-answers", json={"goal": "what is the cash rate today"}, headers={"Idempotency-Key": "k-quick-2"})
    r = client.post("/api/quick-answers", json={"goal": "what is the gold price today"},
                    headers={"Idempotency-Key": "k-quick-2"})
    assert r.status_code == 409
    assert len(service.list(limit=500)) == 1


def test_a_quick_answer_without_a_key_is_not_deduplicated(env):
    client, service = env
    body = {"goal": "what is the cash rate today"}
    client.post("/api/quick-answers", json=body)
    client.post("/api/quick-answers", json=body)
    assert len(service.list(limit=500)) == 2


def test_a_repeat_notebook_quick_answer_with_the_same_key_returns_the_first(env):
    client, service = env
    nid = client.post("/api/notebooks", json={"title": "quick idem"}).json()["id"]
    body = {"goal": "what is the cash rate today"}
    first = client.post(f"/api/notebooks/{nid}/quick-answers", json=body, headers={"Idempotency-Key": "k-nbq-1"})
    again = client.post(f"/api/notebooks/{nid}/quick-answers", json=body, headers={"Idempotency-Key": "k-nbq-1"})
    assert first.status_code == 201 and again.json() == first.json()
    assert len(service.notebooks.turns(nid)) == 1
