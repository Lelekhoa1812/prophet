"""The console reads "a stop was asked for" from the snapshot, so reloading the page does not forget it."""
from prophet_agent.api.service import MissionService


def test_the_snapshot_says_a_stop_was_requested(tmp_path):
    service = MissionService(tmp_path / "p.sqlite", lambda *a, **k: None, {})
    try:
        mid = service.store.create_mission("g", {})
        assert service.snapshot(mid)["cancel_requested"] is False
        with service.store._tx() as c:
            c.execute("UPDATE missions SET cancel_requested=1 WHERE id=?", (mid,))
        assert service.snapshot(mid)["cancel_requested"] is True
    finally:
        service.close()


def test_a_notebook_turn_row_says_it_too(tmp_path):
    service = MissionService(tmp_path / "p.sqlite", lambda *a, **k: None, {})
    try:
        nid = service.notebooks.create("n")["id"]
        mid = service.store.create_mission("g", {}, notebook_id=nid)
        assert service.notebooks.turns(nid)[0]["cancel_requested"] is False
        with service.store._tx() as c:
            c.execute("UPDATE missions SET cancel_requested=1 WHERE id=?", (mid,))
        assert service.notebooks.turns(nid)[0]["cancel_requested"] is True
    finally:
        service.close()
