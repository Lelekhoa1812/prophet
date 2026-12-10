"""Notes sent to a working run reach the planner's next prompt; a run without notes keeps its prompt; ended and quick runs
refuse notes."""
from __future__ import annotations

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.runtime import notes
from prophet_agent.runtime.goal import Memo, _plan_messages
from prophet_agent.runtime.store import Store
from prophet_agent.tools import default_tools
from prophet_agent.usage import run_scope


def _prompt(goal="Forecast AU unemployment"):
    return _plan_messages(goal, {}, [], Memo())[1]["content"]


def test_a_note_reaches_the_next_plan_of_its_own_run_only(tmp_path):
    store = Store(str(tmp_path / "n.sqlite"))
    notes.attach(store)
    try:
        mid = store.create_mission("Forecast AU unemployment", {})
        other = store.create_mission("Gold", {})
        with run_scope(mid):
            plain = _prompt()
        assert "Messages the person sent" not in plain
        notes.add(store, mid, "  Use the  seasonally adjusted series, not trend.  ")
        assert notes.for_run(store, mid)[0]["delivered"] is None
        with run_scope(other):
            assert _prompt() == plain                     # another run's notes are not shown
        with run_scope(mid):
            steered = _prompt()
        assert steered.startswith(plain) and steered.endswith("- Use the seasonally adjusted series, not trend.")
        assert notes.for_run(store, mid)[0]["delivered"] is not None
        assert _prompt() == plain                         # outside any run
    finally:
        notes.attach(None)


def test_notes_are_refused_for_ended_and_quick_runs_and_listed_for_working_ones(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda model=None: None, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    try:
        working = service.store.create_mission("Forecast", {})
        service.store.set_status(working, "running")
        res = client.post(f"/api/missions/{working}/notes", json={"text": "Use quarterly data"})
        assert res.status_code == 201 and res.json()["text"] == "Use quarterly data"
        assert [n["text"] for n in client.get(f"/api/missions/{working}/notes").json()["notes"]] == ["Use quarterly data"]
        assert client.post(f"/api/missions/{working}/notes", json={"text": "x"}).status_code == 422
        done = service.store.create_mission("Done", {})
        service.store.set_status(done, "completed")
        assert client.post(f"/api/missions/{done}/notes", json={"text": "late"}).status_code == 409
        quick = service.store.create_mission("Gold today", {"mode": "quick"})
        service.store.set_status(quick, "running")
        assert client.post(f"/api/missions/{quick}/notes", json={"text": "hi there"}).status_code == 409
        paused = service.store.create_mission("Forecast paused", {})
        service.store.set_status(paused, "checkpoint")
        res = client.post(f"/api/missions/{paused}/notes", json={"text": "Skip the sub-agents; use the ABS series only"})
        assert res.status_code == 201                    # read at the first plan step after Continue
    finally:
        notes.attach(None)


def test_a_checkpointed_run_continues_on_another_model_under_the_notebook_rule(tmp_path):
    import pytest

    from prophet_agent.api.sharing import PolicyRefused

    service = MissionService(tmp_path / "c.sqlite", lambda model=None: None, default_tools())
    started: list[str] = []
    service.start = lambda mid: started.append(mid)
    try:
        mid = service.store.create_mission("Forecast gold", {"model": "fr-code"})
        service.store.set_status(mid, "checkpoint")
        service.continue_mission(mid, model="nvidia/nemotron-3-ultra-550b-a55b")
        m = service.store.mission(mid)
        assert m["budget"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b" and m["budget"]["segment"] == 1
        assert started == [mid]

        nid = service.notebooks.create("Gold")["id"]
        service.set_sharing(nid, {"providers": ["nim"]})
        turn = service.store.create_mission("Forecast gold", {"model": "nvidia/nemotron-3-ultra-550b-a55b"}, notebook_id=nid)
        service.store.set_status(turn, "checkpoint")
        with pytest.raises(PolicyRefused):
            service.continue_mission(turn, model="fr-auto")         # FreeRouter may not receive this notebook's data
        assert service.store.mission(turn)["budget"]["model"] == "nvidia/nemotron-3-ultra-550b-a55b"
    finally:
        notes.attach(None)
