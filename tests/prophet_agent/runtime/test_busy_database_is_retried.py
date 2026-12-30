"""A database held by another process for a moment does not kill a run.

Live, 30 December 2026: three servers shared one ledger on a loaded machine. One lease heartbeat met "database is locked",
the error ended the mission's thread, and five long runs were marked interrupted.
"""
from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from prophet_agent.runtime.runner import Runtime
from prophet_agent.runtime.store import Store


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "p.sqlite")
    s.conn.execute("PRAGMA busy_timeout=50")      # make one attempt give up quickly; the retry is what is under test
    yield s
    s.close()


def _hold_write_lock(path, seconds: float, held: threading.Event) -> threading.Thread:
    def run() -> None:
        other = sqlite3.connect(path, isolation_level=None, timeout=5)
        other.execute("BEGIN IMMEDIATE")
        held.set()
        time.sleep(seconds)
        other.execute("COMMIT")
        other.close()

    t = threading.Thread(target=run)
    t.start()
    return t


def test_a_short_lock_is_waited_out(store):
    mid = store.create_mission("goal", {"max_seconds": 60})
    held = threading.Event()
    t = _hold_write_lock(store.path, 0.8, held)
    held.wait(5)
    store.set_status(mid, "completed")
    t.join()
    assert store.mission(mid)["status"] == "completed"


def test_a_lock_that_never_lifts_still_raises_and_leaves_the_store_usable(store, monkeypatch):
    import prophet_agent.runtime.store as store_module
    monkeypatch.setattr(store_module, "BUSY_RETRIES", 2)
    mid = store.create_mission("goal", {"max_seconds": 60})
    held = threading.Event()
    t = _hold_write_lock(store.path, 1.5, held)
    held.wait(5)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        store.set_status(mid, "completed")
    t.join()
    store.set_status(mid, "completed")            # the in-process lock was released
    assert store.mission(mid)["status"] == "completed"


def test_a_run_stopped_by_a_locked_database_can_be_resumed_not_failed(store, monkeypatch):
    mid = store.create_mission("goal", {"max_seconds": 60})

    def program(ctx):
        raise sqlite3.OperationalError("database is locked")

    result = Runtime(store).run(mid, program)

    assert result["status"] == "interrupted"
    assert store.mission(mid)["status"] == "interrupted"
    again = Runtime(store).run(mid, lambda ctx: {"ok": True})
    assert again["status"] == "completed"


def test_another_database_error_still_fails_the_run(store):
    mid = store.create_mission("goal", {"max_seconds": 60})

    def program(ctx):
        raise sqlite3.OperationalError("no such column: x")

    assert Runtime(store).run(mid, program)["status"] == "failed"
