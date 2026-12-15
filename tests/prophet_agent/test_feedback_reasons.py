"""Down-votes carry a reason. The three reasons the research named for checkable answers (wrong source, unsupported claim,
stale data) are stored as given and counted in the summary; a reason outside the list is kept as "other"."""
from fastapi.testclient import TestClient

from prophet_agent.api import chat_features as chat
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _finished(service, goal):
    mid = service.store.create_mission(goal, {})
    service.store.set_answer(mid, {"answer": "Gold centres on $4,469.", "status": "completed"})
    service.store.set_status(mid, "completed")
    return mid


def test_the_three_source_reasons_are_offered_and_stored_as_given(tmp_path):
    for reason in ("wrong source", "unsupported claim", "stale data"):
        assert reason in chat.FEEDBACK_REASONS
    client, service = _client(tmp_path)
    mids = [_finished(service, f"Forecast gold {i}") for i in range(3)]
    for mid, reason in zip(mids, ("wrong source", "unsupported claim", "stale data")):
        assert client.post(f"/api/missions/{mid}/feedback", json={"rating": "down", "reason": reason}).status_code == 201
        assert client.get(f"/api/missions/{mid}/feedback").json()["feedback"]["reason"] == reason
    summary = client.get("/api/feedback/summary").json()
    assert summary["down"] == 3 and summary["down_reasons"] == {"wrong source": 1, "unsupported claim": 1, "stale data": 1}


def test_a_reason_outside_the_list_is_kept_as_other(tmp_path):
    client, service = _client(tmp_path)
    mid = _finished(service, "Forecast gold")
    client.post(f"/api/missions/{mid}/feedback", json={"rating": "down", "reason": "I dislike the colour"})
    assert client.get(f"/api/missions/{mid}/feedback").json()["feedback"]["reason"] == "other"
