"""Carry a mission on from its stored evidence when its stored steps no longer replay on the current code.

Motivation (2026-12-22): a continued mission first replays every stored step, and the replay must ask for the same steps in the same
order. Any change to the loop between two parts broke that: none of the 42 stored missions a person could continue got past
its replay, and the person saw a failed mission after pressing Continue.

Logic: the stored steps are the record, not the path. When a replay no longer matches, the mission's budget gets a ``carry``
mark (written once, before any new work), and the lead starts again at a step number past every stored one, with its history
rebuilt from the ledger: each tool result, each sub-agent's report, the person's answers and the judge's last verdicts. No finished tool
call is run again. The mark is stored, so a crash during the new part resumes from the same evidence and replays only what
came after it."""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

_TAG = re.compile(r":(d\d+(?:\.(a\d+))?)(?::|$)")


def _plain(store: Any) -> Any:
    """The store itself behind a run's lease-bound view; both read the same database, and nothing here writes."""
    from prophet_agent.runtime.store import LeaseBound
    return store._store if isinstance(store, LeaseBound) else store


def mark(store: Any, mission_id: str, start: int, block: int) -> dict | None:
    """The carry mark for a mission as its ledger stands, or None when nothing was stored since the last one."""
    store = _plain(store)
    with store.lock:
        rows = store.conn.execute("SELECT idx FROM steps WHERE mission_id=? AND status='done'", (mission_id,)).fetchall()
        seq = store.conn.execute("SELECT MAX(seq) FROM child_agent_events WHERE mission_id=?", (mission_id,)).fetchone()[0]
    if not rows:
        return None
    # Past the last lead step, and past any block of numbers a parallel sub-agent used, so new work never meets an old number.
    last = max(max(r["idx"] if r["idx"] < block else r["idx"] // block for r in rows), 0)
    old = (store.mission(mission_id)["budget"] or {}).get("carry")
    if old and last <= int(old["idx"]) + 1:
        return None
    return {"idx": last, "start": start, "seq": int(seq or 0), "at": time.time()}


def history(store: Any, mission_id: str, carry: dict, partial: Callable[[list[dict]], str]) -> list[dict]:
    """The lead's history up to the carry mark, rebuilt from the ledger in the order the work finished."""
    store = _plain(store)
    with store.lock:
        steps = store.conn.execute("SELECT idx, name, output_json, updated FROM steps WHERE mission_id=? AND status='done' "
                                   "AND updated<=? ORDER BY updated, idx", (mission_id, carry["at"])).fetchall()
        reports = store.conn.execute("SELECT agent_id, payload_json, created FROM child_agent_events WHERE mission_id=? AND "
                                     "kind='report' AND seq<=? ORDER BY seq", (mission_id, carry["seq"])).fetchall()
        agents = store.conn.execute("SELECT agent_id, agent_type, brief FROM child_agents WHERE mission_id=? AND agent_id<>'main'",
                                    (mission_id,)).fetchall()
    rows: list[tuple[float, dict]] = []
    work: dict[str, list[dict]] = {}
    when: dict[str, float] = {}
    lanes: dict[str, dict] = {}
    asked: list[dict] = []
    for s in steps:
        name, value = s["name"], (json.loads(s["output_json"]) or {}).get("v") if s["output_json"] else None
        if name.startswith("lane:") and name.endswith(":end") and isinstance(value, dict):
            lanes[str(value.get("agent_id"))] = value
            rows.append((s["updated"], value))
            continue
        if name == "plan:first" and isinstance(value, dict):
            asked = [{"question": "Plan for this work: " + str(value.get("plan") or "")}]
        elif name == "plan:approve":
            rows.append((s["updated"], {"kind": "ask_user", "questions": asked, "answers": value}))
        tag = _TAG.search(name)
        if tag is None or not isinstance(value, dict):
            continue
        kind, agent = name.split(":", 1)[0], tag.group(2)
        if agent:
            when[agent] = s["updated"]
            if kind == "act":
                work.setdefault(agent, []).append(value)
        elif kind in ("plan", "auto", "eval", "eval2", "evalstall"):
            asked = value.get("questions") or asked
            if kind.startswith("eval") and value.get("verdict") == "not_met":
                rows.append((s["updated"], {"kind": "evaluation", "verdict": "not_met", "missing": str(value.get("reason") or "")}))
        elif kind == "act":
            rows.append((s["updated"], value))
        elif kind in ("ask", "evalask"):
            rows.append((s["updated"], {"kind": "ask_user" if kind == "ask" else "evaluator_question", "questions": asked,
                                        "answers": value}))
    told = set(lanes)
    for r in reports:
        if r["agent_id"] not in lanes:
            told.add(r["agent_id"])
            rows.append((r["created"], json.loads(r["payload_json"])))
    # A sub-agent that never reported still hands over what it read, and keeps its number, so a new one cannot take it.
    known = {a["agent_id"]: a for a in agents}
    for agent in sorted(set(work) | set(known) - told, key=lambda a: (len(a), a)):
        if agent in told:
            continue
        read, row = work.get(agent, []), known.get(agent)
        rows.append((when.get(agent, carry["at"]), {
            "kind": "subagent", "agent_id": agent, "agent_type": row["agent_type"] if row else "general",
            "task": str(row["brief"] if row else "")[:600], "status": "partial" if read else "not_met",
            "answer": partial(read) if read else "", "reason": "its report was not stored", "evidence": read, "tools": []}))
    rows.sort(key=lambda r: r[0])
    out = [dict(r) for _, r in rows]
    for n, row in enumerate(out, 1):
        if row.get("kind") == "tool":
            row["step"] = n
    out.append({"kind": "continued", "note": "Prophet changed since the earlier part of this work. Its evidence is above and still "
                "stands: build on it, do not gather it again, and check that dated figures are still current."})
    return out


__all__ = ["history", "mark"]
