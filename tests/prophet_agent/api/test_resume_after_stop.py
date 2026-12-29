"""Resume is a newer decision than an unfinished Stop.

A process that dies after Stop is pressed but before the run honours it leaves the mission interrupted with the cancel
flag set. Resume must not then end the mission at its first step.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.nim.errors import NotConfigured


def _no_planner(*args, **kwargs):
    raise NotConfigured("no planner for this test")


@pytest.fixture()
def service(tmp_path):
    svc = MissionService(tmp_path / "p.sqlite", _no_planner, {})
    yield svc
    svc.store.close()


def test_resume_clears_a_stop_that_was_never_honoured(service, monkeypatch):
    mid = service.store.create_mission("interrupted while stopping", {"max_seconds": 60})
    with service.store.lock:
        service.store.conn.execute("UPDATE missions SET status='interrupted', cancel_requested=1 WHERE id=?", (mid,))
    started: list[bool] = []
    monkeypatch.setattr(service, "start", lambda m: started.append(service.store.is_cancel_requested(m)))
    res = TestClient(create_app(service)).post(f"/api/missions/{mid}/resume")
    assert res.status_code == 202, res.text
    assert started == [False]


@pytest.mark.parametrize("action", ["continue_mission", "answer_now"])
def test_a_checkpoint_action_clears_a_stop_that_was_never_honoured(service, monkeypatch, action):
    mid = service.store.create_mission("checkpoint while stopping", {"max_seconds": 60})
    with service.store.lock:
        service.store.conn.execute("UPDATE missions SET status='checkpoint', cancel_requested=1 WHERE id=?", (mid,))
    started: list[bool] = []
    monkeypatch.setattr(service, "start", lambda m: started.append(service.store.is_cancel_requested(m)))
    getattr(service, action)(mid)
    assert started == [False]


def test_a_refused_resume_keeps_the_stop(service, monkeypatch):
    mid = service.store.create_mission("interrupted while stopping", {"max_seconds": 60})
    with service.store.lock:
        service.store.conn.execute("UPDATE missions SET status='interrupted', cancel_requested=1 WHERE id=?", (mid,))

    def refuse(_mid):
        raise ValueError("this question was removed by a rewind")

    monkeypatch.setattr(service, "start", refuse)
    res = TestClient(create_app(service)).post(f"/api/missions/{mid}/resume")
    assert res.status_code == 409
    assert service.store.is_cancel_requested(mid)
