"""Persistence helpers for independent ``/btw`` missions.

Side missions are ordinary durable missions with a stable request key and a parent/root link. They do not
own notebook turns; this lets them run while the parent notebook turn is active.
"""
from __future__ import annotations

import json
import time

from prophet_agent.runtime.store import Store, canonical


def notify_completion(store: Store, side_mission_id: str) -> bool:
    """Publish one compact completion event and, if available, one durable root inbox message."""
    with store._tx() as c:
        link = c.execute("SELECT * FROM side_missions WHERE side_mission_id=?", (side_mission_id,)).fetchone()
        if link is None or link["notified_at"] is not None:
            return False
        side = c.execute("SELECT status,answer_json FROM missions WHERE id=?", (side_mission_id,)).fetchone()
        if side is None or side["status"] not in {"completed", "failed", "cancelled", "outcome_unknown",
                                                   "partial", "stalled", "impossible"}:
            return False
        answer = json.loads(side["answer_json"] or "null")
        compact = str(answer.get("answer", answer.get("text", "")) if isinstance(answer, dict) else answer)[:1200]
        payload = {"side_mission_id": side_mission_id, "status": side["status"], "answer": compact}
        store._emit(c, link["root_mission_id"], "side.completed", payload)
        # An existing root-agent namespace is optional: a side request may predate collaboration sessions.
        has_sessions = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='child_agents'").fetchone()
        main = (c.execute("SELECT 1 FROM child_agents WHERE mission_id=? AND agent_id='main'",
                          (link["root_mission_id"],)).fetchone() if has_sessions else None)
        if main:
            sender = f"side:{side_mission_id}"
            now = time.time()
            c.execute("INSERT OR IGNORE INTO child_agents(mission_id,agent_id,parent_agent_id,mode,agent_type,brief,status,created,updated) "
                      "VALUES(?,?,'main','side','side_request',?,?,?,?)",
                      (link["root_mission_id"], sender, compact[:500], side["status"], now, now))
            body = {"side_mission_id": side_mission_id, "status": side["status"], "text": compact}
            c.execute("INSERT OR IGNORE INTO child_agent_messages(mission_id,sender,recipient,kind,body_json,idem_key,created) "
                      "VALUES(?,?,'main','side.completed',?,?,?)",
                      (link["root_mission_id"], sender, canonical(body), f"side:{side_mission_id}:report", now))
        c.execute("UPDATE side_missions SET notified_at=? WHERE side_mission_id=? AND notified_at IS NULL",
                  (time.time(), side_mission_id))
        return True


def pending_notifications(store: Store) -> list[str]:
    """Return bounded batches of terminal side missions whose notification can be recovered by sweep."""
    with store.lock:
        rows = store.conn.execute(
            "SELECT s.side_mission_id FROM side_missions s JOIN missions m ON m.id=s.side_mission_id "
            "WHERE s.notified_at IS NULL AND m.status IN ('completed','failed','cancelled','outcome_unknown','partial','stalled','impossible') "
            "ORDER BY s.created LIMIT 1000").fetchall()
    return [str(r[0]) for r in rows]
