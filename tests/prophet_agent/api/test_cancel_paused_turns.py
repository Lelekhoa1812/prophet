"""Cancel closes a paused turn. A checkpoint or interrupted turn is unfinished, so Stop must end it."""
from __future__ import annotations

from pathlib import Path

import pytest

from prophet_agent.api.service import MissionService
from prophet_agent.nim.errors import NotConfigured

ROOT = Path(__file__).resolve().parents[3]
PAUSED = ("checkpoint", "budget_exhausted", "iteration_budget", "interrupted")


def _no_planner(*args, **kwargs):
    raise NotConfigured("no planner for this test")


@pytest.fixture()
def service(tmp_path):
    svc = MissionService(tmp_path / "p.sqlite", _no_planner, {})
    yield svc
    svc.store.close()


def _paused(service, status: str) -> str:
    mid = service.store.create_mission(f"paused {status}", {"max_seconds": 60})
    with service.store.lock:
        service.store.conn.execute("UPDATE missions SET status=? WHERE id=?", (status, mid))
    return mid


@pytest.mark.parametrize("status", PAUSED)
def test_cancel_closes_a_paused_turn(service, status):
    mid = _paused(service, status)
    assert service.cancel(mid) == "cancelled"
    assert service.store.mission(mid)["status"] == "cancelled"


def test_cancel_of_a_finished_turn_stays_a_no_op(service):
    mid = service.store.create_mission("done", {"max_seconds": 60})
    with service.store.lock:
        service.store.conn.execute("UPDATE missions SET status=? WHERE id=?", ("completed", mid))
    assert service.cancel(mid) == "completed"
    assert service.store.mission(mid)["status"] == "completed"


def test_api_md_says_cancel_closes_a_paused_turn():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    assert "checkpoint" in text and "interrupted" in text
    stop = text.split("### Stop", 1)[1].split("###", 1)[0]
    assert "checkpoint" in stop
    assert "interrupted" in stop
    brief = text.split("## Driving Prophet from another agent", 1)[1]
    assert "iteration_budget" in brief
    assert "continue" in brief.lower()


def test_api_md_says_the_limit_is_checked_before_the_state_for_continue_and_resume():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    assert "before it checks the state" in text
    assert "check the running-mission limit first" in text


def test_api_md_documents_the_optional_model_body_of_continue():
    text = (ROOT / "API.md").read_text(encoding="utf-8")
    assert '{"model": "<catalogue id>"}' in text
    assert "plans the next part on that model" in text
    assert "`422`" in text and "`503`" in text
