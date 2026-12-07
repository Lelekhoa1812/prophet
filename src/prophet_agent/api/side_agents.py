"""Persistence helpers for independent ``/btw`` missions.

Side missions are ordinary durable missions with a stable request key and a parent/root link. They do not
own notebook turns; this lets them run while the parent notebook turn is active.
"""
from __future__ import annotations

import json
import time

from prophet_agent.runtime.store import Store, canonical


def notify_completion(store: Store, side_mission_id: str) -> bool:
    """Publish one compact completion event and, if available, one durable root inbox message. The full answer is also
    filed in the notebook's workspace (``archive_answer``), so later turns and agents can read it whole."""
    done = _notify(store, side_mission_id)
    if done:
        try:
            archive_answer(store, side_mission_id)
        except Exception:  # noqa: BLE001 - the inbox and event above stand; the archive is a convenience copy
            pass
    return done


SIDE_FOLDER = "sides"


def archive_answer(store: Store, side_mission_id: str) -> str | None:
    """File a finished side answer in full as ``sides/<id>.md`` in the root's notebook workspace space (Mission 17, audit:
    the notebook context carried a 300-character excerpt and nothing could read the rest). The per-turn workspace index then
    lists it for every later mission and agent of the notebook, and context_files reads or greps it. Written once."""
    from prophet_agent.runtime.context_workspace import ContextWorkspace, space_key
    with store.lock:
        row = store.conn.execute(
            "SELECT m.goal,m.status,m.answer_json,r.notebook_id FROM side_missions s JOIN missions m ON m.id=s.side_mission_id "
            "JOIN missions r ON r.id=s.root_mission_id WHERE s.side_mission_id=?", (side_mission_id,)).fetchone()
    if row is None or not row["notebook_id"]:
        return None
    answer = json.loads(row["answer_json"] or "null")
    text = str(answer.get("answer") or answer.get("text") or answer.get("reason") or "" if isinstance(answer, dict)
               else answer or "")
    path = f"{SIDE_FOLDER}/{side_mission_id}.md"
    ws = ContextWorkspace(store)
    key = space_key("notebook", "", row["notebook_id"])
    try:
        ws.read(key, path, scope="shared")
        return path                                  # already filed
    except ValueError:
        pass
    goal = " ".join(str(row["goal"] or "").split())
    body = f"# Side request\n\nAsked: {goal}\n\nStatus: {row['status']}\n\n## Answer\n\n{text.strip() or '(no answer)'}\n"
    ws.write(key, "shared", path, body, f"Side answer: {goal[:120]}", "a /btw answer, kept in full for later turns")
    return path


# Mission 19: a side request that ended is a finished agent. "partial", "stalled" and "impossible" answered with limits, so the
# agent row reads "Done, with gaps" under the closed mission, never "partial" or "stalled" (owner, 2026-12-07).
SIDE_AGENT_STATUS = {"partial": "completed_with_gaps", "stalled": "completed_with_gaps", "impossible": "completed_with_gaps"}


def _notify(store: Store, side_mission_id: str) -> bool:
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
                      (link["root_mission_id"], sender, compact[:500], SIDE_AGENT_STATUS.get(side["status"], side["status"]), now, now))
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
