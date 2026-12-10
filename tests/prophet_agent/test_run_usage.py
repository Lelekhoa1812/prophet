"""Model calls are tagged with the run that made them, sub-agent pools included, and /api/missions/{id}/usage sums them."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from prophet_agent.usage import CURRENT_RUN, UsageLedger, carry_run, in_run, run_scope


def test_calls_inside_a_run_scope_and_its_pools_count_for_that_run(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.sqlite")
    u = {"prompt_tokens": 100, "completion_tokens": 20}

    def call(_i=None):
        ledger.record("fr", "fr-auto", u)

    call()                                              # outside any run: untagged
    with run_scope("run-a"):
        call()
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(carry_run(call), range(3)))   # sub-agents on pool threads
        with ThreadPoolExecutor(max_workers=1) as pool:
            list(pool.map(call, range(1)))              # a pool without carry_run loses the run
    t = threading.Thread(target=in_run("run-b", call))
    t.start(); t.join()
    assert CURRENT_RUN.get() is None

    a = ledger.for_run("run-a")
    assert a["calls"] == 4 and a["prompt_tokens"] == 400 and a["completion_tokens"] == 80
    assert a["by_model"] == [{"provider": "fr", "model": "fr-auto", "calls": 4, "prompt_tokens": 400, "completion_tokens": 80}]
    assert ledger.for_run("run-b")["calls"] == 1
    assert ledger.for_run("nothing") == {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "by_model": []}


def test_an_old_ledger_without_the_run_column_is_upgraded_in_place(tmp_path):
    import sqlite3

    path = tmp_path / "usage.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, at TEXT NOT NULL, provider TEXT "
               "NOT NULL, model TEXT NOT NULL, prompt_tokens INTEGER NOT NULL, completion_tokens INTEGER NOT NULL)")
    db.execute("INSERT INTO calls (ts, at, provider, model, prompt_tokens, completion_tokens) VALUES (1, 'x', 'p', 'm', 5, 5)")
    db.commit(); db.close()
    ledger = UsageLedger(path)
    ledger.record("p", "m", {"prompt_tokens": 1, "completion_tokens": 1}, mission_id="r")
    assert ledger.for_run("r")["calls"] == 1 and ledger.used("m", "1d", now=2) >= 10
