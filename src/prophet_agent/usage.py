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
Prices (the owner's own, per million tokens) sit in a ``prices`` table in the same file, so "clear data" keeps them too. A
run's cost is an estimate: its tokens times those prices, per currency, with unpriced models named rather than counted.
"""
from __future__ import annotations

import contextvars
import math
import sqlite3
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .nim.providers import ModelInfo

DAY = 86_400
WINDOWS: dict[str, int] = {"1d": DAY, "7d": 7 * DAY, "30d": 30 * DAY}
USAGE_FILE = "usage.sqlite"
# Prices are the owner's own figures, per million tokens, in one currency per model. They are estimates: the vendor's bill is
# the record. Only these codes are accepted, so a typo cannot make a price the cost view cannot read.
PRICE_CURRENCIES = ("AUD", "USD", "EUR", "GBP", "NZD", "CAD")
PRICE_MAX_PER_MILLION = 100_000.0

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


def check_price(model: str, currency: str, input_per_million: Any, output_per_million: Any,
                known_models: Collection[str]) -> None:
    """Raise ValueError with the reason a price cannot be stored: an unknown model, currency, or a number that is not a
    finite amount between zero and PRICE_MAX_PER_MILLION per million tokens."""
    if model not in known_models:
        raise ValueError(f"unknown model {model!r}")
    if currency not in PRICE_CURRENCIES:
        raise ValueError(f"currency must be one of {', '.join(PRICE_CURRENCIES)}")
    for label, value in (("input", input_per_million), ("output", output_per_million)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"the {label} price must be a number")
        if not 0 <= value <= PRICE_MAX_PER_MILLION:
            raise ValueError(f"the {label} price must be between 0 and {PRICE_MAX_PER_MILLION:,.0f} per million tokens")


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _count(value: Any) -> int:
    """A reported token count, or 0 when it is missing or not a non-negative whole number."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _reported(usage: Mapping[str, Any]) -> int:
    """1 when the provider reported both prompt and completion counts. 0 when it sent none, or only part: that call's spend
    is unknown, and it must not look like a call that cost nothing (audit 2026-12-23, finding 10)."""
    def has_count(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return int(has_count(usage.get("prompt_tokens")) and has_count(usage.get("completion_tokens")))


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
            if "usage_reported" not in {r[1] for r in db.execute("PRAGMA table_info(calls)")}:
                # Rows before this were stored with counts, so they count as reported.
                db.execute("ALTER TABLE calls ADD COLUMN usage_reported INTEGER NOT NULL DEFAULT 1")
            db.execute("CREATE INDEX IF NOT EXISTS calls_mission ON calls(mission_id)")
            db.execute("CREATE TABLE IF NOT EXISTS prices (model TEXT PRIMARY KEY, currency TEXT NOT NULL, "
                       "input_per_million REAL NOT NULL, output_per_million REAL NOT NULL, at TEXT NOT NULL)")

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
            db.execute("INSERT INTO calls (ts, at, provider, model, prompt_tokens, completion_tokens, mission_id, "
                       "usage_reported) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (ts, iso(ts), provider, model, _count(usage.get("prompt_tokens")),
                        _count(usage.get("completion_tokens")), run, _reported(usage)))

    def totals_since(self, since: float) -> list[dict]:
        """Calls and tokens per model since a time, most tokens first (all runs and calls outside runs)."""
        with self._db() as db:
            rows = db.execute("SELECT provider, model, COUNT(*), COALESCE(SUM(prompt_tokens + completion_tokens), 0) "
                              "FROM calls WHERE ts >= ? GROUP BY provider, model ORDER BY 4 DESC", (since,)).fetchall()
        return [{"provider": r[0], "model": r[1], "calls": r[2], "tokens": r[3]} for r in rows]

    def unreported_calls(self, mission_id: str | None = None, since: float | None = None) -> list[dict]:
        """Calls whose provider sent no usage (or only part of it), per model, for a run or since a time. Their tokens count
        as 0 in every total above, so this is the number to show beside them: the spend of these calls is unknown, not nil."""
        where, args = ["usage_reported = 0"], []
        if mission_id is not None:
            where.append("mission_id = ?"); args.append(mission_id)
        if since is not None:
            where.append("ts >= ?"); args.append(float(since))
        with self._db() as db:
            rows = db.execute("SELECT provider, model, COUNT(*) FROM calls WHERE " + " AND ".join(where)
                              + " GROUP BY provider, model ORDER BY 3 DESC", args).fetchall()
        return [{"provider": r[0], "model": r[1], "calls": r[2]} for r in rows]

    def for_run(self, mission_id: str) -> dict:
        """Model calls and tokens of one run (its sub-agents included), per model and in total. Counts are as the provider
        reported them; a provider that reports none counts 0 tokens for that call (see ``unreported_calls``)."""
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

    def calls_between(self, since: float | None = None, until: float | None = None, mission_id: str | None = None,
                      limit: int = 10_000) -> list[dict]:
        """Single model calls in a time window (since inclusive, until exclusive), each with its run, oldest first."""
        where, args = [], []
        if since is not None:
            where.append("ts >= ?"); args.append(float(since))
        if until is not None:
            where.append("ts < ?"); args.append(float(until))
        if mission_id:
            where.append("mission_id = ?"); args.append(mission_id)
        sql = ("SELECT ts, provider, model, prompt_tokens, completion_tokens, mission_id FROM calls"
               + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts, id LIMIT ?")
        with self._db() as db:
            rows = db.execute(sql, (*args, max(1, int(limit)))).fetchall()
        return [{"ts": r[0], "provider": r[1], "model": r[2], "prompt_tokens": r[3], "completion_tokens": r[4],
                 "mission_id": r[5]} for r in rows]

    def prices(self) -> dict[str, dict]:
        """The owner's price for each model that has one: currency, input and output price per million tokens."""
        with self._db() as db:
            rows = db.execute("SELECT model, currency, input_per_million, output_per_million, at FROM prices").fetchall()
        return {r[0]: {"currency": r[1], "input_per_million": r[2], "output_per_million": r[3], "at": r[4]} for r in rows}

    def set_price(self, model: str, currency: str, input_per_million: float, output_per_million: float,
                  known_models: Collection[str], at: float | None = None) -> None:
        check_price(model, currency, input_per_million, output_per_million, known_models)
        when = iso(self.clock() if at is None else at)
        with self._db() as db:
            db.execute("INSERT INTO prices (model, currency, input_per_million, output_per_million, at) VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT(model) DO UPDATE SET currency = excluded.currency, "
                       "input_per_million = excluded.input_per_million, output_per_million = excluded.output_per_million, "
                       "at = excluded.at",
                       (model, currency, float(input_per_million), float(output_per_million), when))

    def clear_price(self, model: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM prices WHERE model = ?", (model,))

    def cost_for_run(self, mission_id: str) -> dict:
        """An estimate of one run's cost: its tokens times the owner's prices, summed per currency. A model with no price is
        listed as unpriced and adds nothing, so the total is a floor, not the whole bill."""
        run = self.for_run(mission_id)
        prices = self.prices()
        by_currency: dict[str, float] = {}
        unpriced: list[str] = []
        for row in run["by_model"]:
            price = prices.get(row["model"])
            if price is None:
                if row["model"] not in unpriced:
                    unpriced.append(row["model"])
                continue
            amount = (row["prompt_tokens"] * price["input_per_million"]
                      + row["completion_tokens"] * price["output_per_million"]) / 1_000_000
            by_currency[price["currency"]] = by_currency.get(price["currency"], 0.0) + amount
        return {"estimate": True,
                "by_currency": {c: round(v, 6) for c, v in sorted(by_currency.items())},
                "unpriced_models": unpriced}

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
