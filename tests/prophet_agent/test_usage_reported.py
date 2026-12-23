"""Usage ledger: a call whose provider sent no usage block is kept as unknown, not as zero tokens (audit 2026-12-23, finding 10).

The existing views keep their exact output. The unknown calls are read through ``unreported_calls``. A database from before
this change has no flag, so its rows count as reported, as they always did.
"""
from __future__ import annotations

import sqlite3

from prophet_agent.usage import UsageLedger


def _ledger(tmp_path) -> UsageLedger:
    return UsageLedger(tmp_path / "usage.sqlite", clock=lambda: 1000.0)


def test_a_call_without_counts_is_stored_as_unreported_and_its_zero_is_not_read_as_free(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record("nim", "model-a", {"prompt_tokens": 120, "completion_tokens": 30}, mission_id="run-1")
    ledger.record("nim", "model-a", {"prompt_tokens": None, "completion_tokens": None}, mission_id="run-1")
    ledger.record("nim", "model-a", None, mission_id="run-1")

    assert ledger.unreported_calls(mission_id="run-1") == [{"provider": "nim", "model": "model-a", "calls": 2}]
    assert ledger.unreported_calls(mission_id="other") == []
    assert ledger.unreported_calls(since=0) == [{"provider": "nim", "model": "model-a", "calls": 2}]


def test_the_existing_views_keep_their_exact_shape(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record("nim", "model-a", {"prompt_tokens": 10, "completion_tokens": 5}, mission_id="run-1")
    ledger.record("nim", "model-a", {}, mission_id="run-1")
    assert ledger.totals_since(0) == [{"provider": "nim", "model": "model-a", "calls": 2, "tokens": 15}]
    assert ledger.for_run("run-1") == {"calls": 2, "prompt_tokens": 10, "completion_tokens": 5,
                                       "by_model": [{"provider": "nim", "model": "model-a", "calls": 2,
                                                     "prompt_tokens": 10, "completion_tokens": 5}]}
    assert ledger.calls_between(mission_id="run-1")[0].keys() == {"ts", "provider", "model", "prompt_tokens",
                                                                  "completion_tokens", "mission_id"}


def test_a_database_from_before_the_flag_counts_its_rows_as_reported(tmp_path):
    path = tmp_path / "usage.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, at TEXT NOT NULL, "
                   "provider TEXT NOT NULL, model TEXT NOT NULL, prompt_tokens INTEGER NOT NULL, "
                   "completion_tokens INTEGER NOT NULL, mission_id TEXT)")
        db.execute("INSERT INTO calls (ts, at, provider, model, prompt_tokens, completion_tokens, mission_id) "
                   "VALUES (1.0, 'x', 'nim', 'model-a', 7, 3, 'old')")
    ledger = UsageLedger(path, clock=lambda: 1000.0)
    assert ledger.unreported_calls(mission_id="old") == []
    assert ledger.for_run("old")["prompt_tokens"] == 7
