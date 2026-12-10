"""Token usage ledger: one row per successful model call, rolling windows per model, and the budgets Settings holds.

Motivation vs Logic
Motivation: a person paying for several model providers wants to see how many tokens each model has used in the last
day, week and month, and to set a ceiling per model. Every mission and sub-agent call goes through the shared client, so
one hook there covers all of them.
Logic: a small SQLite table in WAL mode (data/usage.sqlite, kept by "clear data" because it is not mission data). Used
tokens for a model are prompt_tokens + completion_tokens as the vendor reported them; cache and reasoning counts are
already inside those two totals, so they are not added again. Windows are rolling: an event counts in a window while
``now - event < window``. The reset time for a window is the moment its oldest counted event leaves it; with no events,
it is now plus the window. The clock is injected so the window maths can be tested without waiting.
"""
from __future__ import annotations

import contextvars
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .nim.providers import ModelInfo

DAY = 86_400
WINDOWS: dict[str, int] = {"1d": DAY, "7d": 7 * DAY, "30d": 30 * DAY}
USAGE_FILE = "usage.sqlite"

# The run a model call belongs to. Set on a run's own thread (run_scope); a worker pool copies it with carry_run, so a
# sub-agent's calls count for the run that started it. Calls outside any run (titles, follow-ups) have none.
CURRENT_RUN: contextvars.ContextVar[str | None] = contextvars.ContextVar("prophet_current_run", default=None)


@contextmanager
def run_scope(mission_id: str) -> Iterator[None]:
    token = CURRENT_RUN.set(mission_id)
    try:
        yield
    finally:
        CURRENT_RUN.reset(token)


def in_run(mission_id: str, fn: Callable[..., Any]) -> Callable[..., Any]:
    """fn wrapped to run inside run_scope(mission_id): the target of a run's thread."""
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with run_scope(mission_id):
            return fn(*args, **kwargs)
    return wrapped


def carry_run(fn: Callable[..., Any]) -> Callable[..., Any]:
    """fn wrapped to run with the calling thread's run, for a ThreadPoolExecutor (which does not copy context)."""
    run = CURRENT_RUN.get()
    if run is None:
        return fn
    return in_run(run, fn)


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _count(value: Any) -> int:
    """A reported token count, or 0 when it is missing or not a non-negative whole number."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


class UsageLedger:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS calls ("
                       "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, at TEXT NOT NULL, "
                       "provider TEXT NOT NULL, model TEXT NOT NULL, "
                       "prompt_tokens INTEGER NOT NULL, completion_tokens INTEGER NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS calls_model_ts ON calls(model, ts)")
            if "mission_id" not in {r[1] for r in db.execute("PRAGMA table_info(calls)")}:
                db.execute("ALTER TABLE calls ADD COLUMN mission_id TEXT")      # rows before this have no run
            db.execute("CREATE INDEX IF NOT EXISTS calls_mission ON calls(mission_id)")

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """One short connection per operation, serialised by the lock. Thread-safe for the process."""
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=10)
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def record(self, provider: str, model: str, usage: Mapping[str, Any] | None, *, at: float | None = None,
               mission_id: str | None = None) -> None:
        ts = self.clock() if at is None else at
        usage = usage or {}
        run = mission_id if mission_id is not None else CURRENT_RUN.get()
        with self._db() as db:
            db.execute("INSERT INTO calls (ts, at, provider, model, prompt_tokens, completion_tokens, mission_id) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (ts, iso(ts), provider, model, _count(usage.get("prompt_tokens")),
                        _count(usage.get("completion_tokens")), run))

    def totals_since(self, since: float) -> list[dict]:
        """Calls and tokens per model since a time, most tokens first (all runs and calls outside runs)."""
        with self._db() as db:
            rows = db.execute("SELECT provider, model, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0) "
                              "FROM calls WHERE ts >= ? GROUP BY provider, model ORDER BY 4 DESC", (since,)).fetchall()
        return [{"provider": r[0], "model": r[1], "calls": r[2], "tokens": r[3]} for r in rows]

    def for_run(self, mission_id: str) -> dict:
        """Model calls and tokens of one run (its sub-agents included), per model and in total. Counts are as the provider
        reported them; a provider that reports none counts 0 tokens for that call."""
        with self._db() as db:
            rows = db.execute("SELECT provider, model, COUNT(*), COALESCE(SUM(prompt_tokens),0), "
                              "COALESCE(SUM(completion_tokens),0) FROM calls WHERE mission_id = ? "
                              "GROUP BY provider, model ORDER BY 3 DESC", (mission_id,)).fetchall()
        by_model = [{"provider": r[0], "model": r[1], "calls": r[2], "prompt_tokens": r[3], "completion_tokens": r[4]}
                    for r in rows]
        return {"calls": sum(m["calls"] for m in by_model),
                "prompt_tokens": sum(m["prompt_tokens"] for m in by_model),
                "completion_tokens": sum(m["completion_tokens"] for m in by_model),
                "by_model": by_model}

    def used(self, model: str, window: str, now: float | None = None) -> int:
        now = self.clock() if now is None else now
        with self._db() as db:
            row = db.execute("SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) FROM calls "
                             "WHERE model = ? AND ts > ?", (model, now - WINDOWS[window])).fetchone()
        return int(row[0])

    def reset_at(self, model: str, window: str, now: float | None = None) -> float:
        """Epoch seconds when the oldest counted event leaves the window, or now + window when nothing is counted."""
        now = self.clock() if now is None else now
        with self._db() as db:
            row = db.execute("SELECT MIN(ts) FROM calls WHERE model = ? AND ts > ?",
                             (model, now - WINDOWS[window])).fetchone()
        oldest = row[0]
        return (oldest if oldest is not None else now) + WINDOWS[window]

    def summary(self, models: Sequence[ModelInfo], budgets: Mapping[str, Mapping[str, int | None]],
                now: float | None = None) -> list[dict]:
        now = self.clock() if now is None else now
        out = []
        for m in models:
            budget = budgets.get(m.id, {})
            out.append({
                "id": m.id, "provider": m.provider, "label": m.label,
                "used": {w: self.used(m.id, w, now) for w in WINDOWS},
                "budget": {w: budget.get(w) for w in WINDOWS},
                "resets": {w: iso(self.reset_at(m.id, w, now)) for w in WINDOWS},
            })
        return out


_LEDGERS: dict[str, UsageLedger] = {}
_LEDGERS_LOCK = threading.Lock()


def ledger_for(data_root: Path) -> UsageLedger:
    """One ledger per data folder for this process, so the transport hook and the API share the same object."""
    key = str((data_root / USAGE_FILE).resolve())
    with _LEDGERS_LOCK:
        if key not in _LEDGERS:
            _LEDGERS[key] = UsageLedger(Path(key))
        return _LEDGERS[key]


__all__ = ["CURRENT_RUN", "DAY", "UsageLedger", "WINDOWS", "carry_run", "in_run", "iso", "ledger_for", "run_scope"]
