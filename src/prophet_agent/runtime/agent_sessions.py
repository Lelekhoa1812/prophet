"""Durable transcripts and coordination state for child agents.

This repository records child work alongside the mission ledger. It does not execute agents or replace the ledger's
idempotent tool calls: callers may mirror each completed child observation here for inspection and restart.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .store import LeaseBound, Store, canonical

PAGE_MAX = 1000
_STATUSES = {"created", "running", "partial", "checkpoint", "completed", "failed", "cancelled", "outcome_unknown",
             "completed_with_gaps", "superseded"}
# Mission 19 (owner, 2026-12-07): sub-agents read "Partly done" under missions that had closed. A mission that ended leaves no
# agent half-open: a partial lane whose report the lead used ends ``completed_with_gaps`` (the gaps stay on its report), and one
# a fresh-context successor completed ends ``superseded``. Both are terminal for an ordinary transition; resume() may continue them.
# Mission 17: a completed agent can be continued by its id (Claude Code resumes by agent id, OpenCode by sessionID, Codex by
# resume_agent). Only resume() takes this edge, after recording the new brief; an ordinary transition still treats completed
# as terminal.
_RESUME_EDGES = {("completed", "running"), ("completed_with_gaps", "running"), ("superseded", "running")}
_TRANSITIONS = {
    "created": {"running", "cancelled", "failed", "outcome_unknown"},
    "running": {"partial", "checkpoint", "completed", "failed", "cancelled", "outcome_unknown"},
    # Partial output is durable and resumable. A resumed agent may continue or finish from it.
    "partial": {"running", "checkpoint", "completed", "completed_with_gaps", "superseded", "failed", "cancelled",
                "outcome_unknown"},
    "checkpoint": {"running", "partial", "completed", "completed_with_gaps", "superseded", "failed", "cancelled",
                   "outcome_unknown"},
    # A lane that failed and whose fresh-context successor completed its brief is superseded, not left "failed".
    "failed": {"superseded"},
    "completed": set(), "cancelled": set(), "outcome_unknown": set(),
    "completed_with_gaps": set(), "superseded": set(),
}


class SessionConflict(RuntimeError):
    """An immutable session identity or terminal lifecycle transition was changed."""


class AgentSessions:
    """SQLite repository accepting an existing :class:`Store` or a database path."""

    def __init__(self, store: Store | str | Path):
        self._caller = store._owner if isinstance(store, LeaseBound) else None
        base = store._store if isinstance(store, LeaseBound) else store
        self.store = base if isinstance(base, Store) else Store(base)
        self._owns_store = not isinstance(base, Store)
        with self.store.lock:
            self.store.conn.executescript("""
            CREATE TABLE IF NOT EXISTS child_agents (
              mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
              agent_id TEXT NOT NULL, parent_agent_id TEXT, mode TEXT NOT NULL, agent_type TEXT NOT NULL,
              brief TEXT NOT NULL, status TEXT NOT NULL, checkpoint_json TEXT, memo TEXT NOT NULL DEFAULT '',
              created REAL NOT NULL, updated REAL NOT NULL,
              PRIMARY KEY(mission_id, agent_id)
            );
            CREATE INDEX IF NOT EXISTS child_agents_by_parent ON child_agents(mission_id, parent_agent_id, created);
            CREATE TABLE IF NOT EXISTS child_agent_events (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT NOT NULL, agent_id TEXT NOT NULL,
              kind TEXT NOT NULL, payload_json TEXT NOT NULL, idem_key TEXT, created REAL NOT NULL,
              FOREIGN KEY(mission_id, agent_id) REFERENCES child_agents(mission_id, agent_id) ON DELETE CASCADE,
              UNIQUE(mission_id, agent_id, idem_key)
            );
            CREATE INDEX IF NOT EXISTS child_agent_events_page ON child_agent_events(mission_id, agent_id, seq);
            CREATE TABLE IF NOT EXISTS child_agent_messages (
              seq INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT NOT NULL, sender TEXT NOT NULL,
              recipient TEXT NOT NULL, kind TEXT NOT NULL, body_json TEXT NOT NULL, idem_key TEXT,
              created REAL NOT NULL, FOREIGN KEY(mission_id, sender) REFERENCES child_agents(mission_id, agent_id),
              FOREIGN KEY(mission_id, recipient) REFERENCES child_agents(mission_id, agent_id),
              UNIQUE(mission_id, idem_key)
            );
            CREATE INDEX IF NOT EXISTS child_agent_messages_inbox ON child_agent_messages(mission_id, recipient, seq);
            CREATE TABLE IF NOT EXISTS child_agent_message_reads (
              mission_id TEXT NOT NULL, message_seq INTEGER NOT NULL REFERENCES child_agent_messages(seq) ON DELETE CASCADE,
              reader TEXT NOT NULL, read_at REAL NOT NULL,
              PRIMARY KEY(mission_id, message_seq, reader)
            );
            """)

    def close(self) -> None:
        if self._owns_store:
            self.store.close()

    def _write(self, mission_id: str):
        """Run a fenced write transaction, retaining LeaseBound identity for the full transaction."""
        store, caller = self.store, self._caller
        class Tx:
            def __enter__(inner):
                store.lock.acquire()
                inner.previous = store._caller
                store._caller = caller if caller is not None else inner.previous
                try:
                    store.conn.execute("BEGIN IMMEDIATE")
                    store._fence(store.conn, mission_id)
                except BaseException:
                    if store.conn.in_transaction:
                        store.conn.execute("ROLLBACK")
                    store._caller = inner.previous
                    store.lock.release()
                    raise
                return store.conn
            def __exit__(inner, exc_type, *_):
                try:
                    if exc_type:
                        store.conn.execute("ROLLBACK")
                    else:
                        try:
                            store.conn.execute("COMMIT")
                        except BaseException:
                            if store.conn.in_transaction:
                                store.conn.execute("ROLLBACK")
                            raise
                finally:
                    store._caller = inner.previous
                    store.lock.release()
                return False
        return Tx()

    @staticmethod
    def _page_size(limit: int) -> int:
        if isinstance(limit, bool) or int(limit) < 1:
            raise ValueError("limit must be a positive integer")
        return min(int(limit), PAGE_MAX)

    def create(self, mission_id: str, agent_id: str, *, parent_agent_id: str | None = None,
               mode: str = "delegate", agent_type: str, brief: str, status: str = "created") -> dict:
        """Create once by the stable (mission, agent_id) key; retries return the same record."""
        if not mission_id or not agent_id or not mode or not agent_type:
            raise ValueError("mission_id, agent_id, mode, and agent_type are required")
        if status not in _STATUSES:
            raise ValueError(f"unknown status {status!r}")
        now = time.time()
        with self._write(mission_id) as c:
            existing = c.execute("SELECT * FROM child_agents WHERE mission_id=? AND agent_id=?",
                                 (mission_id, agent_id)).fetchone()
            identity = (parent_agent_id, mode, agent_type, brief)
            if existing:
                if tuple(existing[k] for k in ("parent_agent_id", "mode", "agent_type", "brief")) != identity:
                    raise SessionConflict(f"child agent {agent_id!r} already exists with a different identity")
                out = dict(existing)
                out["checkpoint"] = json.loads(out.pop("checkpoint_json") or "null")
                return out
            c.execute("INSERT INTO child_agents (mission_id,agent_id,parent_agent_id,mode,agent_type,brief,status,created,updated) "
                      "VALUES (?,?,?,?,?,?,?,?,?)", (mission_id, agent_id, parent_agent_id, mode, agent_type, brief,
                                                       status, now, now))
            c.execute("INSERT INTO child_agent_events (mission_id,agent_id,kind,payload_json,created) VALUES (?,?,?,?,?)",
                      (mission_id, agent_id, "created", canonical({"status": status}), now))
            return dict(c.execute("SELECT * FROM child_agents WHERE mission_id=? AND agent_id=?",
                                 (mission_id, agent_id)).fetchone())

    def get(self, mission_id: str, agent_id: str) -> dict:
        with self.store.lock:
            row = self.store.conn.execute("SELECT * FROM child_agents WHERE mission_id=? AND agent_id=?",
                                          (mission_id, agent_id)).fetchone()
        if row is None:
            raise KeyError((mission_id, agent_id))
        out = dict(row)
        out["checkpoint"] = json.loads(out.pop("checkpoint_json") or "null")
        return out

    def list(self, mission_id: str, *, parent_agent_id: str | None = None, after_agent_id: str | None = None,
             limit: int = 100) -> dict:
        """List children in creation/key order. Cursor is the last returned stable agent id."""
        limit = self._page_size(limit)
        clauses, args = ["mission_id=?"], [mission_id]
        if parent_agent_id is not None:
            clauses.append("parent_agent_id=?"); args.append(parent_agent_id)
        if after_agent_id is not None:
            clauses.append("agent_id>?" ); args.append(after_agent_id)
        with self.store.lock:
            rows = self.store.conn.execute("SELECT * FROM child_agents WHERE " + " AND ".join(clauses) +
                                           " ORDER BY agent_id LIMIT ?", (*args, limit + 1)).fetchall()
        more = len(rows) > limit
        records = [dict(r) for r in rows[:limit]]
        for row in records:
            row["checkpoint"] = json.loads(row.pop("checkpoint_json") or "null")
        return {"items": records, "next_cursor": records[-1]["agent_id"] if more and records else None}

    def transition(self, mission_id: str, agent_id: str, status: str, *, expected: str | None = None,
                   reason: str = "", _resuming: bool = False) -> dict:
        if status not in _STATUSES:
            raise ValueError(f"unknown status {status!r}")
        with self._write(mission_id) as c:
            row = c.execute("SELECT status FROM child_agents WHERE mission_id=? AND agent_id=?",
                             (mission_id, agent_id)).fetchone()
            if row is None:
                raise KeyError((mission_id, agent_id))
            old = row["status"]
            if expected is not None and old != expected:
                raise SessionConflict(f"expected status {expected!r}, found {old!r}")
            if status == old:
                return self.get(mission_id, agent_id)
            if status not in _TRANSITIONS[old] and not (_resuming and (old, status) in _RESUME_EDGES):
                raise SessionConflict(f"cannot transition child agent from {old!r} to {status!r}")
            now = time.time()
            c.execute("UPDATE child_agents SET status=?,updated=? WHERE mission_id=? AND agent_id=?",
                      (status, now, mission_id, agent_id))
            c.execute("INSERT INTO child_agent_events (mission_id,agent_id,kind,payload_json,created) VALUES (?,?,?,?,?)",
                      (mission_id, agent_id, "status", canonical({"from": old, "to": status, "reason": reason}), now))
        return self.get(mission_id, agent_id)

    def checkpoint(self, mission_id: str, agent_id: str, checkpoint: Any, *, memo: str | None = None,
                   idem_key: str | None = None) -> None:
        """Replace the resumable checkpoint/memo as one durable update."""
        now = time.time()
        with self._write(mission_id) as c:
            payload = canonical({"checkpoint": checkpoint, "memo": memo})
            if idem_key is not None:
                old = c.execute("SELECT kind,payload_json FROM child_agent_events WHERE mission_id=? AND agent_id=? AND idem_key=?",
                                (mission_id, agent_id, idem_key)).fetchone()
                if old:
                    if old["kind"] != "checkpoint" or old["payload_json"] != payload:
                        raise SessionConflict("checkpoint idempotency key was reused with different content")
                    return
            cur = c.execute("UPDATE child_agents SET checkpoint_json=?,memo=COALESCE(?,memo),updated=? "
                            "WHERE mission_id=? AND agent_id=? AND status IN ('running','checkpoint')",
                            (canonical(checkpoint), memo, now, mission_id, agent_id))
            if cur.rowcount != 1:
                if not c.execute("SELECT 1 FROM child_agents WHERE mission_id=? AND agent_id=?", (mission_id, agent_id)).fetchone():
                    raise KeyError((mission_id, agent_id))
                raise SessionConflict("checkpoint requires a running or checkpoint child agent")
            c.execute("INSERT INTO child_agent_events (mission_id,agent_id,kind,payload_json,idem_key,created) VALUES (?,?,?,?,?,?)",
                      (mission_id, agent_id, "checkpoint", payload, idem_key, now))

    def resume(self, mission_id: str, agent_id: str, brief: str, *, idem_key: str) -> dict:
        """Continue an existing agent under its own id: record the new brief as a ``resumed`` event, then mark it running.
        Retries with the same key are no-ops, so a replay resumes once."""
        current = self.get(mission_id, agent_id)
        # The keyed payload holds only the brief: a replay after an interruption finds the agent in another status, and a
        # status in the payload would make the same key conflict (Mission 17 review). The status change is its own event.
        self.append(mission_id, agent_id, "resumed", {"brief": brief}, idem_key=idem_key)
        if current["status"] in ("completed", "partial", "checkpoint", "completed_with_gaps", "superseded"):
            return self.transition(mission_id, agent_id, "running", reason="resumed", _resuming=True)
        return current

    def append(self, mission_id: str, agent_id: str, kind: str, payload: Any, *, idem_key: str | None = None) -> int:
        """Append a transcript event. Optional key makes retries idempotent."""
        if not kind:
            raise ValueError("kind is required")
        with self._write(mission_id) as c:
            if not c.execute("SELECT 1 FROM child_agents WHERE mission_id=? AND agent_id=?", (mission_id, agent_id)).fetchone():
                raise KeyError((mission_id, agent_id))
            if idem_key is not None:
                old = c.execute("SELECT seq,kind,payload_json FROM child_agent_events WHERE mission_id=? AND agent_id=? AND idem_key=?",
                                (mission_id, agent_id, idem_key)).fetchone()
                if old:
                    if old["kind"] != kind or old["payload_json"] != canonical(payload):
                        raise SessionConflict("transcript idempotency key was reused with different content")
                    return int(old["seq"])
            cur = c.execute("INSERT INTO child_agent_events (mission_id,agent_id,kind,payload_json,idem_key,created) "
                            "VALUES (?,?,?,?,?,?)", (mission_id, agent_id, kind, canonical(payload), idem_key, time.time()))
            return int(cur.lastrowid)

    def transcript(self, mission_id: str, agent_id: str, *, after_seq: int = 0, limit: int = 100) -> dict:
        limit = self._page_size(limit)
        with self.store.lock:
            rows = self.store.conn.execute("SELECT seq,kind,payload_json,created FROM child_agent_events "
                                           "WHERE mission_id=? AND agent_id=? AND seq>? ORDER BY seq LIMIT ?",
                                           (mission_id, agent_id, after_seq, limit + 1)).fetchall()
        more = len(rows) > limit
        items = [{"seq": r["seq"], "kind": r["kind"], "payload": json.loads(r["payload_json"]), "created": r["created"]}
                 for r in rows[:limit]]
        return {"items": items, "next_cursor": items[-1]["seq"] if more and items else None}

    def last_event(self, mission_id: str, agent_id: str, kind: str) -> Any | None:
        """The payload of the agent's newest event of this kind, or None."""
        with self.store.lock:
            row = self.store.conn.execute("SELECT payload_json FROM child_agent_events WHERE mission_id=? AND agent_id=? "
                                          "AND kind=? ORDER BY seq DESC LIMIT 1", (mission_id, agent_id, kind)).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def send(self, mission_id: str, sender: str, recipient: str, body: Any, *, kind: str = "message",
             idem_key: str) -> dict:
        """Send within one mission's child-agent namespace; retries return the original message."""
        if not idem_key:
            raise ValueError("idem_key is required")
        with self._write(mission_id) as c:
            old = c.execute("SELECT * FROM child_agent_messages WHERE mission_id=? AND idem_key=?",
                            (mission_id, idem_key)).fetchone()
            if old:
                if old["sender"] != sender or old["recipient"] != recipient or old["body_json"] != canonical(body) or old["kind"] != kind:
                    raise SessionConflict("message idempotency key was reused with different content")
                return self._message(old, False)
            cur = c.execute("INSERT INTO child_agent_messages (mission_id,sender,recipient,kind,body_json,idem_key,created) "
                            "VALUES (?,?,?,?,?,?,?)", (mission_id, sender, recipient, kind, canonical(body), idem_key, time.time()))
            return self._message(c.execute("SELECT * FROM child_agent_messages WHERE seq=?", (cur.lastrowid,)).fetchone(), False)

    @staticmethod
    def _message(r: sqlite3.Row, read: bool) -> dict:
        return {"seq": r["seq"], "mission_id": r["mission_id"], "sender": r["sender"], "recipient": r["recipient"],
                "kind": r["kind"], "body": json.loads(r["body_json"]), "created": r["created"], "read": read}

    def inbox(self, mission_id: str, recipient: str, *, after_seq: int = 0, limit: int = 100,
              unread_only: bool = False, mark_read: bool = False) -> dict:
        limit = self._page_size(limit)
        with self._write(mission_id) if mark_read else self._read_tx() as c:
            sql = "SELECT m.*, EXISTS(SELECT 1 FROM child_agent_message_reads r WHERE r.mission_id=m.mission_id " \
                  "AND r.message_seq=m.seq AND r.reader=?) AS was_read FROM child_agent_messages m " \
                  "WHERE m.mission_id=? AND m.recipient=? AND m.seq>?"
            args: list[Any] = [recipient, mission_id, recipient, after_seq]
            if unread_only:
                sql += " AND NOT EXISTS(SELECT 1 FROM child_agent_message_reads r WHERE r.mission_id=m.mission_id " \
                       "AND r.message_seq=m.seq AND r.reader=?)"
                args.append(recipient)
            rows = c.execute(sql + " ORDER BY m.seq LIMIT ?", (*args, limit + 1)).fetchall()
            more = len(rows) > limit
            rows = rows[:limit]
            if mark_read:
                now = time.time()
                c.executemany("INSERT OR IGNORE INTO child_agent_message_reads (mission_id,message_seq,reader,read_at) VALUES (?,?,?,?)",
                              [(mission_id, r["seq"], recipient, now) for r in rows])
            items = [self._message(r, bool(r["was_read"]) or mark_read) for r in rows]
        return {"items": items, "next_cursor": items[-1]["seq"] if more and items else None}

    def acknowledge(self, mission_id: str, reader: str, message_seqs: list[int]) -> None:
        """Mark only delivered messages as read, after the caller has applied any response clipping."""
        seqs = list(dict.fromkeys(message_seqs))
        if not seqs:
            return
        if any(isinstance(seq, bool) or not isinstance(seq, int) or seq < 1 for seq in seqs):
            raise ValueError("message sequence ids must be positive integers")
        with self._write(mission_id) as c:
            placeholders = ",".join("?" for _ in seqs)
            rows = c.execute(f"SELECT seq FROM child_agent_messages WHERE mission_id=? AND recipient=? "
                             f"AND seq IN ({placeholders})", (mission_id, reader, *seqs)).fetchall()
            found = {int(r["seq"]) for r in rows}
            if found != set(seqs):
                raise ValueError("can only acknowledge messages delivered to this agent in this mission")
            now = time.time()
            c.executemany("INSERT OR IGNORE INTO child_agent_message_reads (mission_id,message_seq,reader,read_at) "
                          "VALUES (?,?,?,?)", [(mission_id, seq, reader, now) for seq in seqs])

    def _read_tx(self):
        """Hold the Store lock for a consistent read; mirror _tx's context-manager interface without a write lock."""
        class Read:
            def __enter__(inner):
                self.store.lock.acquire()
                return self.store.conn
            def __exit__(inner, *_):
                self.store.lock.release()
        return Read()


AgentSessionRepository = AgentSessions
