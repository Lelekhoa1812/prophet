"""The request field for a turned-off tool: unknown names are refused before a mission row exists, and the tool list the
console shows names the tools it can turn off."""
import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


@pytest.fixture(autouse=True)
def no_real_keys(monkeypatch):
    import prophet_agent.nim.transport as transport
    monkeypatch.setattr(transport, "load_keys", lambda *a, **k: [])


def _client(tmp_path):
    service = MissionService(tmp_path / "deny_api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def test_an_unknown_tool_name_is_refused_before_a_mission_is_made(tmp_path):
    client, service = _client(tmp_path)
    count = lambda: service.store.conn.execute("SELECT COUNT(*) FROM missions").fetchone()[0]
    before = count()
    r = client.post("/api/missions", json={"goal": "forecast demand", "denied_tools": ["no_such_tool"]})
    assert r.status_code == 422
    assert "no_such_tool" in r.text
    assert count() == before, "a refused request left a mission row"


def test_the_tool_list_names_each_tool_the_console_can_turn_off(tmp_path):
    client, _ = _client(tmp_path)
    names = {t["name"] for t in client.get("/api/tools").json()}
    assert names, "the tool list is empty"
    assert names <= set(default_tools())
