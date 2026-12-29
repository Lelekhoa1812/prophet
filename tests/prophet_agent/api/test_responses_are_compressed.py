"""Large JSON responses travel compressed. A mission snapshot can be tens of megabytes of repeated evidence."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.nim.errors import NotConfigured


def _no_planner(*args, **kwargs):
    raise NotConfigured("no planner for this test")


@pytest.fixture()
def client(tmp_path):
    svc = MissionService(tmp_path / "p.sqlite", _no_planner, {})
    http = TestClient(create_app(svc))
    http.big = svc.store.create_mission("a long question " * 400, {"max_seconds": 60})
    yield http
    svc.store.close()


def test_a_large_response_is_compressed_when_the_caller_accepts_it(client):
    res = client.get(f"/api/missions/{client.big}", headers={"Accept-Encoding": "gzip"})
    assert res.status_code == 200
    assert res.headers.get("content-encoding") == "gzip"
    assert res.json()["id"] == client.big


def test_a_caller_that_does_not_accept_gzip_gets_plain_json(client):
    res = client.get(f"/api/missions/{client.big}", headers={"Accept-Encoding": "identity"})
    assert res.headers.get("content-encoding") is None


def test_a_tiny_response_is_left_alone(client):
    res = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert res.headers.get("content-encoding") is None


@pytest.mark.parametrize("media", [
    "application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
])
def test_already_compressed_documents_are_left_alone(client, media):
    from prophet_agent.api import app as api_app
    assert media in api_app.GZIP_SKIP
