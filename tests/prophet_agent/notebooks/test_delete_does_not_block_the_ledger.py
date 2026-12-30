"""A delete never holds the ledger's write lock while it searches for run folders a fork still uses.

Live, 30 December 2026: one notebook delete on a 1.6 GB ledger held the lock for minutes (one search of every step, tool
result and event for each run folder), and three runs that were working at the time failed with "database is locked".
"""
from __future__ import annotations

import sqlite3
import uuid

import pytest

from prophet_agent import cleanup
from prophet_agent.api import service as service_module
from prophet_agent.api.service import MissionService
from prophet_agent import notebooks as notebooks_module
from prophet_agent.sandbox.runner import SANDBOX_ROOT
from prophet_agent.tools import default_tools


class NoBrain:
    def decide(self, messages, schema, name):
        raise AssertionError("no planner call expected in these tests")


@pytest.fixture()
def service(tmp_path):
    svc = MissionService(tmp_path / "p.sqlite", lambda: NoBrain(), default_tools(), tools_factory=default_tools)
    yield svc
    svc.store.close()


def _run_folder() -> str:
    rid = uuid.uuid4().hex
    (SANDBOX_ROOT / rid).mkdir(parents=True)
    return rid


def _turn(service, nid: str, run_ids: list[str]) -> str:
    turn = service.create_turn(nid, "forecast units")
    for rid in run_ids:
        service.store.append_event(turn, "tool.result", {"run_id": rid})
    service.store.set_status(turn, "cancelled")
    return turn


def _probe(module, monkeypatch, path) -> list[bool]:
    """Record, at each search for named runs, whether another process could start writing to the ledger."""
    free: list[bool] = []
    real = module.runs_still_named

    def wrapped(c, run_ids):
        other = sqlite3.connect(path, isolation_level=None, timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
            free.append(True)
        except sqlite3.OperationalError:
            free.append(False)
        finally:
            other.close()
        return real(c, run_ids)

    monkeypatch.setattr(module, "runs_still_named", wrapped)
    return free


def test_notebook_delete_searches_with_the_ledger_free(service, monkeypatch):
    nid = service.notebooks.create("A")["id"]
    other = service.notebooks.create("B")["id"]
    own, shared = _run_folder(), _run_folder()
    _turn(service, nid, [own, shared])
    _turn(service, other, [shared])
    free = _probe(notebooks_module, monkeypatch, service.store.path)

    service.notebooks.delete(nid)

    assert free == [True]
    assert not (SANDBOX_ROOT / own).exists()
    assert (SANDBOX_ROOT / shared).is_dir()


def test_forecast_delete_searches_with_the_ledger_free(service, monkeypatch):
    mission = service.create("forecast units")
    run = _run_folder()
    service.store.append_event(mission, "tool.result", {"run_id": run})
    service.store.set_status(mission, "cancelled")
    free = _probe(service_module, monkeypatch, service.store.path)

    service.delete(mission)

    assert free == [True]
    assert not (SANDBOX_ROOT / run).exists()


def test_the_search_reads_each_ledger_table_once_however_many_runs(service):
    nid = service.notebooks.create("A")["id"]
    ids = [uuid.uuid4().hex for _ in range(40)]
    named = ids[::4]
    _turn(service, nid, named)
    seen: list[str] = []
    service.store.conn.set_trace_callback(seen.append)

    kept = cleanup.runs_still_named(service.store.conn, ids)

    service.store.conn.set_trace_callback(None)
    assert kept == set(named)
    assert len(seen) <= 5, len(seen)


def test_an_id_named_only_in_a_path_is_still_kept(service):
    nid = service.notebooks.create("A")["id"]
    rid = uuid.uuid4().hex
    turn = _turn(service, nid, [])
    service.store.append_event(turn, "tool.result", {"path": f"runs/{rid}/out/table.csv"})

    assert cleanup.runs_still_named(service.store.conn, [rid]) == {rid}
