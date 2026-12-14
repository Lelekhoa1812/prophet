"""Notes from the person to a run that is working ("steering"): read by the planner at its next step.

Motivation vs Logic
Motivation: a long run that heads the wrong way (the wrong country, a horizon the person did not mean) could only be
stopped and asked again, losing its work. Chat products let a person add a message mid-run that the agent reads at its
next step (Claude Code, Cursor and ChatGPT agent all do this).
Logic: notes live in their own table beside the runs (run_notes). The planner's prompt gains a block with the run's
notes at its volatile tail (after the evidence), found through usage.CURRENT_RUN, which the run's thread and its worker
pools carry. A run with no notes gets the prompt it always had. A note is marked delivered the first time a prompt
includes it. Replay is unaffected: a resumed run reads its stored decisions and does not re-plan completed steps.
"""
from __future__ import annotations

import threading
import time
from typing import Any

NOTE_MAX_CHARS = 1000
NOTES_PER_RUN = 20

_lock = threading.Lock()
_store: Any = None
_ready: set[int] = set()        # stores whose table exists, so a plan step does not re-run the CREATE


def attach(store: Any) -> None:
    """The store whose notes the planner reads. The service attaches its own; without one, no prompt carries notes."""
    global _store
    with _lock:
        _store = store
    if store is not None:
        _ensure(store)


def _ensure(store: Any) -> None:
    if id(store) in _ready:
        return
    with store.lock, store.conn:
        store.conn.execute("CREATE TABLE IF NOT EXISTS run_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT "
                           "NOT NULL, ts REAL NOT NULL, text TEXT NOT NULL, delivered REAL)")
        store.conn.execute("CREATE INDEX IF NOT EXISTS run_notes_mission ON run_notes(mission_id)")
    _ready.add(id(store))


def add(store: Any, mission_id: str, text: str) -> dict:
    text = " ".join(str(text or "").split())
    if len(text) < 2:
        raise ValueError("a note needs some text")
    if len(text) > NOTE_MAX_CHARS:
        raise ValueError(f"a note is at most {NOTE_MAX_CHARS} characters")
    _ensure(store)
    with store.lock, store.conn:
        n = store.conn.execute("SELECT COUNT(*) FROM run_notes WHERE mission_id=?", (mission_id,)).fetchone()[0]
        if n >= NOTES_PER_RUN:
            raise ValueError(f"at most {NOTES_PER_RUN} notes per run")
        cur = store.conn.execute("INSERT INTO run_notes (mission_id, ts, text) VALUES (?,?,?)", (mission_id, time.time(), text))
        row = store.conn.execute("SELECT * FROM run_notes WHERE id=?", (cur.lastrowid,)).fetchone()
    return _row(row)


class NoteRead(ValueError):
    """A note the planner has already read. Its text is part of a prompt that was sent, so it cannot change or go."""


def _undelivered(store: Any, mission_id: str, note_id: int) -> None:
    """Raises KeyError for a note this run does not hold, NoteRead for one the planner has read."""
    row = store.conn.execute("SELECT delivered FROM run_notes WHERE id=? AND mission_id=?", (note_id, mission_id)).fetchone()
    if row is None:
        raise KeyError(note_id)
    if row["delivered"] is not None:
        raise NoteRead("the planner has already read this note, so it cannot be changed or withdrawn")


def update(store: Any, mission_id: str, note_id: int, text: str) -> dict:
    """Changes the text of a note the planner has not read yet. The same limits as add() apply."""
    text = " ".join(str(text or "").split())
    if len(text) < 2:
        raise ValueError("a note needs some text")
    if len(text) > NOTE_MAX_CHARS:
        raise ValueError(f"a note is at most {NOTE_MAX_CHARS} characters")
    _ensure(store)
    with store.lock, store.conn:
        _undelivered(store, mission_id, note_id)
        store.conn.execute("UPDATE run_notes SET text=? WHERE id=? AND mission_id=?", (text, note_id, mission_id))
        row = store.conn.execute("SELECT * FROM run_notes WHERE id=?", (note_id,)).fetchone()
    return _row(row)


def withdraw(store: Any, mission_id: str, note_id: int) -> None:
    """Removes a note the planner has not read yet."""
    _ensure(store)
    with store.lock, store.conn:
        _undelivered(store, mission_id, note_id)
        store.conn.execute("DELETE FROM run_notes WHERE id=? AND mission_id=?", (note_id, mission_id))


def _row(r: Any) -> dict:
    return {"id": r["id"], "ts": r["ts"], "text": r["text"], "delivered": r["delivered"]}


def for_run(store: Any, mission_id: str) -> list[dict]:
    _ensure(store)
    with store.lock:
        rows = store.conn.execute("SELECT * FROM run_notes WHERE mission_id=? ORDER BY id", (mission_id,)).fetchall()
    return [_row(r) for r in rows]


def prompt_block() -> str:
    """The notes block for the current run's planner prompt, or "" (no store, no run, or no notes). Marks them delivered."""
    from prophet_agent.usage import CURRENT_RUN
    run = CURRENT_RUN.get()
    with _lock:
        store = _store
    if store is None or run is None:
        return ""
    try:
        notes = for_run(store, run)
        if not notes:
            return ""
        with store.lock, store.conn:
            store.conn.execute("UPDATE run_notes SET delivered=? WHERE mission_id=? AND delivered IS NULL", (time.time(), run))
    except Exception:  # noqa: BLE001 - a notes failure must never stop the plan
        return ""
    lines = "\n".join(f"- {n['text']}" for n in notes)
    return ("Messages the person sent while you were working (newest last). Follow them where they apply; if one changes "
            "the goal, change course now rather than finishing the old plan:\n" + lines)
