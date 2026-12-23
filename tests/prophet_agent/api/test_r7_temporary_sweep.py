"""The temporary-chat sweep runs on the orphan sweeper, not inside GET /api/missions (round 7, item 5).

Temporary chats are never in the list (the list filters them out), so the list shows the same rows either way; the
sweep is only moved to the thread that already runs every 30 seconds.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


def test_listing_missions_does_not_delete_an_expired_temporary_chat(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    try:
        client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
        mid = service.create("a temporary question", temporary=True)
        service.store.set_status(mid, "completed")
        with service.store.lock:
            service.store.conn.execute("UPDATE missions SET updated=0 WHERE id=?", (mid,))
        assert client.get("/api/missions").status_code == 200
        assert service.store.mission(mid)["id"] == mid                  # still there: the list does not sweep
        service.sweep()
        import pytest
        with pytest.raises(KeyError):
            service.store.mission(mid)                                   # the sweeper removes it
    finally:
        service.close()
