"""Mission-scoped communication and transcript reads for child agents."""
from __future__ import annotations

import json
from typing import Any

from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.runner import Tool

ROSTER_PAGE = 1000
TRANSCRIPT_PAGE = 1000
PAGE_CHARS = 24_000
MESSAGE_CHARS = 12_000
TASK_EXCERPT_CHARS = 240
ALLOWED = {"action", "to", "text", "kind", "after_seq", "after_agent_id", "limit", "mark_read", "unread_only",
           "max_chars"}


def _excerpt(brief: str) -> str:
    """Extract only the first task line; never expose the full instructions in a roster."""
    for line in brief.splitlines():
        line = line.strip()
        if line.lower().startswith("task:"):
            return line[5:].strip()[:TASK_EXCERPT_CHARS]
    return " ".join(brief.split())[:TASK_EXCERPT_CHARS]


def agent_messages_tool(sessions: AgentSessions, mission_id: str, scope: str) -> Tool:
    """Bind messaging to the caller's child-agent identity and parent mission."""
    if not isinstance(sessions, AgentSessions):
        raise TypeError("sessions must be an AgentSessions repository")
    if not mission_id or not scope:
        raise ValueError("mission_id and scope are required")

    def run(args: dict, _key: str) -> dict:
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        extra = sorted(set(args) - ALLOWED)
        if extra:
            raise ValueError(f"unknown arguments {extra}; allowed: {', '.join(sorted(ALLOWED))}")
        action = args.get("action") or "inbox"
        if action not in ("roster", "list", "send", "inbox", "report", "transcript"):
            raise ValueError("action must be roster, list, send, inbox, report, or transcript")

        if action in ("roster", "list"):
            limit = _integer(args.get("limit", 100), "limit", 1, ROSTER_PAGE)
            page = sessions.list(mission_id, after_agent_id=_cursor(args.get("after_agent_id")), limit=limit)
            items = [{"agent_id": x["agent_id"], "parent_agent_id": x["parent_agent_id"], "mode": x["mode"],
                      "agent_type": x["agent_type"], "status": x["status"], "task": _excerpt(x["brief"])}
                     for x in page["items"]]
            return {"items": items, "next_cursor": page["next_cursor"]}

        if action == "send":
            to = args.get("to")
            if not isinstance(to, str) or not to.strip():
                raise ValueError("to must be a child agent id in this mission, or main")
            to = to.strip()
            if to == scope:
                raise ValueError("to must name a different agent")
            # Existence checks also prevent sending across missions: the message FK and mission id are both fixed here.
            try:
                sessions.get(mission_id, scope)
                sessions.get(mission_id, to)
            except KeyError as exc:
                raise ValueError(f"unknown agent {exc.args[0][1]!r} in this mission") from None
            text = args.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("text must be a non-empty string")
            if len(text) > MESSAGE_CHARS:
                raise ValueError(f"text is at most {MESSAGE_CHARS} characters")
            kind = args.get("kind", "message")
            if not isinstance(kind, str) or not kind.strip() or len(kind) > 60:
                raise ValueError("kind must be non-empty text of at most 60 characters")
            msg = sessions.send(mission_id, scope, to, {"text": text}, kind=kind, idem_key=f"tool:{_key}")
            return {"sent": True, "seq": msg["seq"], "to": to, "kind": kind}

        if action == "inbox":
            after = _integer(args.get("after_seq", 0), "after_seq", 0, 2**63 - 1)
            limit = _integer(args.get("limit", 100), "limit", 1, TRANSCRIPT_PAGE)
            mark_read = args.get("mark_read", False)
            if not isinstance(mark_read, bool):
                raise ValueError("mark_read must be true or false")
            unread_only = args.get("unread_only", False)
            if not isinstance(unread_only, bool):
                raise ValueError("unread_only must be true or false")
            page = sessions.inbox(mission_id, scope, after_seq=after, limit=limit, mark_read=False,
                                  unread_only=unread_only)
            bounded = _bound_page(page, _integer(args.get("max_chars", PAGE_CHARS), "max_chars", 512, PAGE_CHARS))
            if mark_read:
                # A clipped page must not consume messages that were never returned in full. In particular, _bound_page
                # can replace one oversized event with an excerpt; that excerpt is not an acknowledgement.
                ack = [item["seq"] for item in bounded["items"] if not item.get("truncated")]
                sessions.acknowledge(mission_id, scope, ack)
                acked = set(ack)
                for item in bounded["items"]:
                    if item.get("seq") in acked:
                        item["read"] = True
            return bounded

        raise ValueError(f"{action} requires agent_id")

    # Keep the public schema strict while supporting agent_id only for a report or a transcript.
    #
    # Any agent of the mission may read what another one did. Only the lead could until 2026-12-22, when 111 of 122 tries by
    # sub-agents were refused in one comparison: a seat projection never got the polls another agent had compiled, and every
    # agent sent to build on earlier reports came back empty. They all work for one person on one mission, and another
    # mission stays out of reach. Which figures of a report count as evidence is settled in runtime/grounding.py.
    def checked_run(args: dict, key: str) -> dict:
        if isinstance(args, dict) and args.get("action") == "report" and "agent_id" in args:
            permitted = {"action", "agent_id", "report"}  # SPX 57eb17a1 copied the help text into a report field
            if extra := sorted(set(args) - ALLOWED - permitted):
                raise ValueError(f"unknown arguments {extra}; allowed: {', '.join(sorted(permitted))}")
            agent_id = args.get("agent_id")
            if not isinstance(agent_id, str) or not agent_id:
                raise ValueError("agent_id must be non-empty text")
            return _report(sessions, mission_id, agent_id)
        if isinstance(args, dict) and args.get("action") == "transcript" and "agent_id" in args:
            # The transcript action has one additional, explicitly scoped argument.
            permitted = ALLOWED | {"agent_id"}
            extra = sorted(set(args) - permitted)
            if extra:
                raise ValueError(f"unknown arguments {extra}; allowed: {', '.join(sorted(permitted))}")
            agent_id = args.get("agent_id")
            if not isinstance(agent_id, str) or not agent_id:
                raise ValueError("agent_id must be non-empty text")
            _known(sessions, mission_id, agent_id)
            after = _integer(args.get("after_seq", 0), "after_seq", 0, 2**63 - 1)
            limit = _integer(args.get("limit", 100), "limit", 1, TRANSCRIPT_PAGE)
            page = sessions.transcript(mission_id, agent_id, after_seq=after, limit=limit)
            return _bound_page(page, _integer(args.get("max_chars", PAGE_CHARS), "max_chars", 512, PAGE_CHARS))
        return run(args, key)

    return Tool("agent_messages", checked_run, idempotent=True, title="Agent messages",
                activity="Checking agent messages")


REPORT_FIELDS = ("agent_id", "name", "status", "task", "answer", "findings", "figures", "files", "limits", "unverified")


def _known(sessions: AgentSessions, mission_id: str, agent_id: str) -> dict:
    try:
        return sessions.get(mission_id, agent_id)
    except KeyError:
        raise ValueError(f"unknown agent {agent_id!r} in this mission; action=roster lists them") from None


def _report(sessions: AgentSessions, mission_id: str, agent_id: str) -> dict:
    """The last report an agent handed over, with the figures in it no tool printed. Its raw evidence stays in the transcript."""
    status = _known(sessions, mission_id, agent_id)["status"]
    last = sessions.last_event(mission_id, agent_id, "report")
    if last is None:
        return {"agent_id": agent_id, "status": status, "answer": "", "note": "this agent has not handed over a report yet"}
    return {k: last[k] for k in REPORT_FIELDS if last.get(k)}


def _integer(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return value


def _cursor(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError("after_agent_id must be a non-empty agent id")
    return value


def _bound_page(page: dict, max_chars: int) -> dict:
    """Keep a page within a character budget, retaining a usable event cursor."""
    kept = []
    used = len('{"items":[],"next_cursor":null}')
    cursor = None
    source = page["items"]
    for item in source:
        encoded = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        cost = len(encoded) + (1 if kept else 0)
        if used + cost <= max_chars:
            kept.append(item)
            used += cost
            cursor = item["seq"]
            continue
        if not kept:
            # One unusually large event still advances the cursor and carries a clear, bounded excerpt.
            budget = max(1, max_chars - used - 128)
            clipped = {"seq": item["seq"], "kind": item["kind"], "truncated": True,
                       "payload_excerpt": encoded[:budget]}
            kept.append(clipped)
            cursor = item["seq"]
        break
    more = len(source) > len(kept) or page.get("next_cursor") is not None
    return {"items": kept, "next_cursor": cursor if more else None}


AGENT_MESSAGES_SPEC = {
    "name": "agent_messages",
    "title": "Agent messages",
    "activity": "Checking agent messages",
    "description": "Read another agent's finished report, the mission's roster and transcripts, send a message to a sibling or the lead, "
                   "and read your inbox. Sender and mission are fixed by the runtime. Inbox reads do not mark messages read "
                   "unless requested, so replay returns the same observations.",
    "args": {
        "action": "report, roster (or list), send, inbox (default), or transcript",
        "to": "recipient child agent id, or main (send only)",
        "text": "message text (send only)",
        "kind": "optional message kind, defaults to message",
        "agent_id": "whose report or transcript to read; report is what the agent handed over, transcript is every step it took",
        "after_agent_id": "roster cursor from next_cursor",
        "after_seq": "message or transcript cursor, defaults to 0",
        "limit": "page size, from 1 to 1000",
        "mark_read": "inbox only; defaults to false for replay-safe reads",
        "unread_only": "inbox only; filter to messages not previously marked read",
        "max_chars": "maximum characters returned in one inbox or transcript page",
    },
}
