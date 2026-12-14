"""Notebook poll cursor (audit D8): GET /api/notebooks/{id} returns a version digest; a poll that sends it back as ``since`` gets
``unchanged`` while nothing changed, and the whole notebook again once the title (or any part of the body) has changed."""
from __future__ import annotations

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


class ScriptedBrain:
    def decide(self, messages, schema, name):
        return {"action": "finish", "rationale": "done"}


def _client(tmp_path):
    service = MissionService(tmp_path / "version.sqlite", lambda model=None: ScriptedBrain(), default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000")


def test_an_unchanged_notebook_answers_with_its_version_only(tmp_path):
    client = _client(tmp_path)
    nid = client.post("/api/notebooks", json={"title": "Versions"}).json()["id"]
    first = client.get(f"/api/notebooks/{nid}").json()
    assert first["version"] and first["title"] == "Versions" and "turns" in first
    again = client.get(f"/api/notebooks/{nid}", params={"since": first["version"]}).json()
    assert again == {"unchanged": True, "version": first["version"]}


def test_a_changed_notebook_returns_the_whole_body_with_a_new_version(tmp_path):
    client = _client(tmp_path)
    nid = client.post("/api/notebooks", json={"title": "Before"}).json()["id"]
    old = client.get(f"/api/notebooks/{nid}").json()["version"]
    client.patch(f"/api/notebooks/{nid}", json={"title": "After"})
    body = client.get(f"/api/notebooks/{nid}", params={"since": old}).json()
    assert "unchanged" not in body and body["title"] == "After" and body["version"] != old


def test_a_stale_or_unknown_version_gets_the_whole_body(tmp_path):
    client = _client(tmp_path)
    nid = client.post("/api/notebooks", json={"title": "Stale"}).json()["id"]
    body = client.get(f"/api/notebooks/{nid}", params={"since": "not-a-version"}).json()
    assert body["title"] == "Stale" and "turns" in body and "unchanged" not in body
    assert client.get(f"/api/notebooks/{nid}", params={"since": "x" * 65}).status_code == 422



def test_saved_instructions_round_trip_and_reach_the_analyst_context(tmp_path):
    service = MissionService(tmp_path / "rules.sqlite", lambda model=None: ScriptedBrain(), default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    nid = client.post("/api/notebooks", json={"title": "Rules"}).json()["id"]
    before = client.get(f"/api/notebooks/{nid}").json()["version"]
    assert client.patch(f"/api/notebooks/{nid}", json={"instructions": "All values in AUD; year ends 30 June."}).status_code == 200
    after = client.get(f"/api/notebooks/{nid}").json()
    assert after["instructions"] == "All values in AUD; year ends 30 June." and after["version"] != before
    assert "All values in AUD; year ends 30 June." in service.notebooks.context(nid)
    assert client.patch(f"/api/notebooks/{nid}", json={"instructions": "x" * 2001}).status_code == 422
