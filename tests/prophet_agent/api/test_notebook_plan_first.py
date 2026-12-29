"""A notebook question can ask to approve a plan before the first tool runs, the same way a quick forecast can."""
from __future__ import annotations

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


class ScriptedBrain:
    def decide(self, messages, schema, name):
        if name == "research_plan":
            return {}
        if name == "plan":
            return {"action": "finish", "rationale": "done"}
        return {"verdict": "met", "reason": "ok", "answer": "all good"}


def _client(tmp_path):
    service = MissionService(tmp_path / "nb_plan.sqlite", lambda model=None: ScriptedBrain(), default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def test_a_notebook_turn_can_ask_to_approve_a_plan_first(tmp_path):
    client, service = _client(tmp_path)
    client.put("/api/settings", json={"llm": {"providers": {"claude": {"enabled": True}}}})
    nid = client.post("/api/notebooks", json={"title": "Plan first"}).json()["id"]

    asked = client.post(f"/api/notebooks/{nid}/turns",
                        json={"goal": "forecast the cash rate", "plan_first": True})
    assert asked.status_code == 201, asked.text
    turn = asked.json()["id"]
    assert service.store.mission(turn)["budget"].get("plan_first") is True
    cancelled = client.post(f"/api/missions/{turn}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    service.wait(turn, timeout=10)
    assert service.store.mission(turn)["status"] in ("cancelled", "completed", "waiting_user", "partial")

    plain = client.post(f"/api/notebooks/{nid}/turns", json={"goal": "what stands out"})
    assert plain.status_code == 201, plain.text
    other = plain.json()["id"]
    service.wait(other, timeout=10)
    assert not service.store.mission(other)["budget"].get("plan_first")
