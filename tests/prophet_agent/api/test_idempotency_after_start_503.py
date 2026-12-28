"""A retry after a start that failed with 503 must not create a second mission."""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.nim.errors import NotConfigured
from prophet_agent.tools import default_tools


class _Blocker:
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


def test_a_retry_after_start_503_returns_the_first_mission_and_creates_no_second(env, monkeypatch):
    client, service = env

    def boom(mission_id):
        raise NotConfigured("the planner is not configured")

    monkeypatch.setattr(service, "start", boom)
    body = {"goal": "Forecast weekly demand for the next 8 weeks"}
    headers = {"Idempotency-Key": "k-start-503"}
    first = client.post("/api/missions", json=body, headers=headers)
    assert first.status_code == 503
    listed = service.list(limit=500)
    assert len(listed) == 1
    first_id = listed[0]["id"]
    again = client.post("/api/missions", json=body, headers=headers)
    assert again.status_code == 201
    assert again.json()["id"] == first_id
    assert len(service.list(limit=500)) == 1
