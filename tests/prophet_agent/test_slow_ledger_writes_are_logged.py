"""A ledger write that waits or holds for a long time is logged with where it is in the code (31 December 2026).

Motivation: on 30 December a panel round stalled with nothing written for five minutes, and no record said what held the
database. Logic: past a threshold, a waiting write names the thread holding the lock (or says another process does), and a
write that held it names itself. Only file, line and function are logged.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time

import pytest

from prophet_agent.runtime import store as store_module


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "SLOW_WRITE_S", 0.2)
    monkeypatch.setattr(store_module, "BUSY_PAUSE_S", 0.05)
    s = store_module.Store(tmp_path / "m.sqlite")
    s.conn.execute("PRAGMA busy_timeout=150")
    yield s
    s.close()


def messages(caplog):
    return [r.getMessage() for r in caplog.records if "ledger write" in r.getMessage()]


def test_a_quick_write_is_not_logged(store, caplog):
    with caplog.at_level(logging.WARNING):
        with store._tx():
            pass
    assert messages(caplog) == []


def a_long_delete(store, held, seconds):
    with store._tx():
        held.set()
        time.sleep(seconds)


def test_a_long_hold_names_itself_and_a_waiter_names_the_holder(store, caplog):
    held = threading.Event()
    with caplog.at_level(logging.WARNING):
        t = threading.Thread(target=a_long_delete, args=(store, held, 0.6))
        t.start()
        held.wait(2)
        with store._tx():
            pass
        t.join()
    text = "\n".join(messages(caplog))
    assert "waiting" in text and "a_long_delete" in text, text
    assert "held the lock" in text, text


def test_a_lock_held_by_another_process_is_said_to_be(store, caplog, tmp_path):
    other = sqlite3.connect(tmp_path / "m.sqlite", isolation_level=None, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    threading.Timer(0.5, lambda: other.execute("COMMIT")).start()
    with caplog.at_level(logging.WARNING):
        with store._tx():
            pass
    text = "\n".join(messages(caplog))
    assert "another process" in text, text
    other.close()


# Review, 31 December: a thread waiting for another process already holds this process's lock and is the holder to name.
def a_first_writer(store):
    with store._tx():
        pass


def test_the_thread_waiting_for_another_process_is_named_as_holder(store, caplog, tmp_path):
    other = sqlite3.connect(tmp_path / "m.sqlite", isolation_level=None, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    threading.Timer(0.7, lambda: other.execute("COMMIT")).start()
    with caplog.at_level(logging.WARNING):
        t = threading.Thread(target=a_first_writer, args=(store,))
        t.start()
        time.sleep(0.05)
        with store._tx():
            pass
        t.join()
    assert any("held by" in m and "a_first_writer" in m.split("held by")[1] for m in messages(caplog)), messages(caplog)
    assert store_module._HOLDERS == {}
    other.close()
