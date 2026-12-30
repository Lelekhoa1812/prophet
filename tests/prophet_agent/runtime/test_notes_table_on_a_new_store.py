"""A new store always gets its notes table.

Gate run of 30 December 2026: a mission read answered 500 with "no such table: run_notes". The table's existence was
remembered by memory address, which a new store can take over from one that was collected."""
from prophet_agent.runtime import notes
from prophet_agent.runtime.store import Store


def test_a_store_at_a_reused_address_still_gets_the_table(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "id", lambda _obj: 1, raising=False)      # every store shares one address
    first, second = Store(tmp_path / "a.sqlite"), Store(tmp_path / "b.sqlite")
    mid = second.create_mission("goal", {"max_seconds": 60})

    notes.for_run(first, first.create_mission("goal", {"max_seconds": 60}))

    assert notes.for_run(second, mid) == []
    first.close()
    second.close()
