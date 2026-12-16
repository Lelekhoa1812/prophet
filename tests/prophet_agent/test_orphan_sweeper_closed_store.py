"""The orphan sweeper stops when its store is closed under it, and keeps retrying other failures.

Gate runs logged "orphan sweep failed: ProgrammingError" every 30 seconds after a store was closed without the service being
closed. A closed store cannot be swept again, so the loop should end quietly."""
from __future__ import annotations

import logging
import sqlite3
import threading

from prophet_agent.api.service import MissionService


def _service_with_sweep(exc: Exception | None, calls: list[int]):
    svc = MissionService.__new__(MissionService)
    svc._stop = threading.Event()
    svc.SWEEP_EVERY_S = 0.0

    def sweep():
        calls.append(1)
        if len(calls) >= 3 or exc is None:
            svc._stop.set()
            return []
        raise exc

    svc.sweep = sweep
    return svc


def test_a_closed_store_ends_the_sweeper_without_a_warning(caplog):
    calls: list[int] = []
    svc = _service_with_sweep(sqlite3.ProgrammingError("Cannot operate on a closed database."), calls)
    with caplog.at_level(logging.INFO, logger="prophet_agent.api.service"):
        t = threading.Thread(target=svc._sweep_loop)
        t.start()
        t.join(5)
    assert not t.is_alive()
    assert len(calls) == 1                     # it stopped after the first failure, not after retrying
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_another_failure_is_still_logged_and_retried(caplog):
    calls: list[int] = []
    svc = _service_with_sweep(sqlite3.OperationalError("database is locked"), calls)
    with caplog.at_level(logging.INFO, logger="prophet_agent.api.service"):
        t = threading.Thread(target=svc._sweep_loop)
        t.start()
        t.join(5)
    assert not t.is_alive()
    assert len(calls) == 3                     # retried until the sweep succeeded
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 2 and "orphan sweep failed" in warnings[0].getMessage()
