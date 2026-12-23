"""Durability fixes from the architecture audit of 2026-12-23 (audit2/architecture.md).

Each test names its finding. Stores are opened on temporary files only.
"""
from __future__ import annotations

import time

import pytest

from prophet_agent.runtime.store import Store


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "ledger.sqlite")
    yield s
    s.close()


def _mission(store, mid, status, lease_owner=None, lease_until=0.0):
    now = time.time()
    with store.lock:
        store.conn.execute("INSERT INTO missions (id, goal, status, budget_json, created, updated, lease_owner, lease_until) "
                           "VALUES (?,?,?,?,?,?,?,?)", (mid, "g", status, "{}", now, now, lease_owner, lease_until))


# F-03: the tool-call index exists, and an existing database gets it when it is opened again.

def test_the_tool_calls_mission_index_is_created_on_open(tmp_path):
    path = tmp_path / "old.sqlite"
    first = Store(path)
    first.conn.execute("DROP INDEX IF EXISTS tool_calls_by_mission")      # a database made before the index existed
    first.close()
    second = Store(path)
    try:
        names = {r[0] for r in second.conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='tool_calls'")}
        assert "tool_calls_by_mission" in names
        plan = " ".join(str(r[3]) for r in second.conn.execute(
            "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM tool_calls WHERE mission_id=? AND lane=?", ("m", "delegated")))
        assert "tool_calls_by_mission" in plan
    finally:
        second.close()


def test_the_index_build_keeps_the_existing_rows(tmp_path):
    path = tmp_path / "rows.sqlite"
    first = Store(path)
    _mission(first, "m1", "completed")
    with first.lock:
        first.conn.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, updated) "
                           "VALUES ('k1','m1',0,'t','{}','done',0)")
    first.conn.execute("DROP INDEX IF EXISTS tool_calls_by_mission")
    first.close()
    second = Store(path)
    try:
        assert second.conn.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0] == 1
    finally:
        second.close()


# F-09: the wipe refuses a run that is created but has no lease yet, inside its own transaction.

def test_the_wipe_refuses_a_created_run_that_has_no_lease(store):
    _mission(store, "c1", "created")
    with pytest.raises(RuntimeError, match="still running"):
        store.wipe_ledger()
    assert store.conn.execute("SELECT COUNT(*) FROM missions").fetchone()[0] == 1


def test_the_wipe_still_clears_finished_runs(store):
    _mission(store, "f1", "completed")
    store.wipe_ledger()
    assert store.conn.execute("SELECT COUNT(*) FROM missions").fetchone()[0] == 0


# F-01: a lease is renewed while a step runs, so a call longer than the lease is not taken over by another process.

def test_a_step_longer_than_its_lease_is_not_swept_by_another_store(tmp_path):
    import threading

    from prophet_agent.runtime.runner import Runtime

    path = tmp_path / "live.sqlite"
    a, b = Store(path), Store(path)
    try:
        mid = a.create_mission("forecast", {})
        box = {}

        def program(ctx):
            ctx.step("slow", lambda c: (time.sleep(2.5), "done")[1])
            return {"status": "met", "answer": "done"}

        worker = threading.Thread(target=lambda: box.update(Runtime(a, owner="A").run(mid, program, lease_s=1.0)))
        worker.start()
        time.sleep(1.5)                      # the lease would have lapsed here without a heartbeat
        swept = b.interrupt_orphans()
        worker.join(15)
        assert swept == [], "another process must not mark a live run interrupted"
        assert box["status"] == "completed"
    finally:
        a.close()
        b.close()


def test_the_heartbeat_thread_is_gone_when_the_run_ends(tmp_path):
    import threading

    from prophet_agent.runtime.runner import Runtime

    s = Store(tmp_path / "hb.sqlite")
    try:
        mid = s.create_mission("forecast", {})
        Runtime(s, owner="A").run(mid, lambda ctx: {"status": "met", "answer": "ok"}, lease_s=0.6)
        left = [t.name for t in threading.enumerate() if t.name.startswith("lease-heartbeat")]
        assert left == []
    finally:
        s.close()


def test_a_heartbeat_never_renews_a_lease_another_runtime_has_taken(tmp_path):
    from prophet_agent.runtime.runner import Runtime

    s = Store(tmp_path / "taken.sqlite")
    try:
        mid = s.create_mission("forecast", {})

        def program(ctx):
            def slow(c):
                s.conn.execute("UPDATE missions SET lease_owner='B', lease_until=0 WHERE id=?", (mid,))   # B takes over
                time.sleep(1.2)                                                                             # two beats pass
                return "from A"
            ctx.step("slow", slow)
            return {"status": "met", "answer": "from A"}

        result = Runtime(s, owner="A").run(mid, program, lease_s=0.6)
        assert result == {"status": "lease_lost"}
        assert s.mission(mid)["lease_owner"] == "B"
    finally:
        s.close()


# F-05 (architecture): the lane allowance holds when lanes start calls at the same time.

def test_parallel_delegated_calls_never_pass_the_allowance(tmp_path):
    import threading

    s = Store(tmp_path / "lanes.sqlite")
    try:
        mid = s.create_mission("forecast", {})
        barrier = threading.Barrier(12)
        results = []

        def go(i):
            barrier.wait()
            results.append(s.tool_start_within(mid, 0, "web_research", {"q": i}, f"k{i}", lane="delegated", cap=5))

        threads = [threading.Thread(target=go, args=(i,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        assert results.count(True) == 5
        assert s.count_tool_calls(mid, lane="delegated") == 5
    finally:
        s.close()


# F-06 (architecture): a Python job past its deadline is failed, even when its body never checks the deadline.

def test_a_job_body_that_never_checks_its_deadline_is_not_reported_succeeded(monkeypatch, tmp_path):
    from prophet_agent.local_llm import jobs as jobs_mod
    from prophet_agent.local_llm import paths
    from prophet_agent.local_llm.jobs import JobManager

    monkeypatch.setattr(paths, "jobs_dir", lambda: tmp_path)
    manager = JobManager()

    def body(job):
        for _ in range(10):                  # no job.check(): the body runs past its deadline
            time.sleep(0.1)
        return {"done": True}

    job = manager.start("t:deadline", "test", "no check", body, deadline_s=0.3)
    end = time.time() + 20
    while job.status in jobs_mod.ACTIVE and time.time() < end:
        time.sleep(0.05)
    assert job.status == "failed"
    assert "deadline" in (job.error or "")
