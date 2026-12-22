"""The side endpoint runs a separate worker while the notebook lead remains blocked."""
import threading
import time

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.goal import GoalConfig
from prophet_agent.runtime.runner import Tool


def wait_until(predicate):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("worker did not reach the expected state")


def test_side_api_finishes_and_reports_while_lead_runs(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def hold(_args, _key):
        entered.set()
        assert release.wait(10)
        return {"released": True}

    class Brain:
        def __init__(self, lead):
            self.plans, self.lead = 0, lead

        def decide(self, messages, schema, name):
            if name == "eval":
                return {"verdict": "met", "reason": "checked", "answer": "Finding checked."}
            if name == "research_plan":
                return {}
            self.plans += 1
            if self.plans == 1 and self.lead:
                return {"action": "call_tool", "tool": "hold", "args": {}, "rationale": "wait"}
            return {"action": "finish", "rationale": "checked"}

    brains = []

    def brain_factory(*a, **k):
        brain = Brain(lead=not brains)
        brains.append(brain)
        return brain

    svc = MissionService(tmp_path / "api.sqlite", brain_factory,
                         {"hold": Tool("hold", hold, idempotent=True)},
                         goal_cfg=GoalConfig(auto_delegate=False, max_iterations=4))
    nb = svc.notebooks.create("Concurrent work")
    parent = svc.create_turn(nb["id"], "Lead waits for release")
    try:
        svc.start(parent)
        assert entered.wait(5)
        with TestClient(create_app(svc)) as client:
            body = {"goal": "/btw Check the side detail", "request_key": "side-api-retry"}
            response = client.post(f"/api/missions/{parent}/sides", json=body)
            assert response.status_code == 202, response.text
            side = response.json()["id"]
            wait_until(lambda: svc.store.mission(side)["status"] == "completed")
            wait_until(lambda: svc.store.side_link(side)["notified_at"] is not None)
            assert svc.store.mission(parent)["status"] == "running"
            assert svc.store.mission(parent)["goal"] == "Lead waits for release"
            assert svc.store.mission(side)["notebook_id"] is None
            assert client.post(f"/api/missions/{parent}/sides", json=body).json()["id"] == side
            rows = client.get(f"/api/missions/{parent}/sides").json()
            assert [r["id"] for r in rows] == [side]
            assert rows[0]["answer"] == "Finding checked."
            inbox = AgentSessions(svc.store).inbox(parent, "main")
            assert len(inbox["items"]) == 1
            assert inbox["items"][0]["body"]["text"] == "Finding checked."
            assert client.post(f"/api/missions/{parent}/sides", json={**body, "goal": "Changed task"}).status_code == 422
            roster = client.get(f"/api/missions/{parent}/agents").json()
            assert roster["items"][0]["agent_id"] == "main"
            assert client.get(f"/api/missions/{parent}/agents/main/transcript").status_code == 200
            release.set()
            wait_until(lambda: svc.store.mission(parent)["status"] == "completed")
    finally:
        release.set()
        svc.close()
