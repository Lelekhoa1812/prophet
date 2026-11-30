"""event_calendar: the dated political, policy and release events ahead of (and just behind) the forecast target.

Motivation vs Logic
Motivation (Mission 11): events that move the six targets (central-bank meetings, releases, budgets, elections, trade
deadlines, football windows) were searched for in each run and kept nowhere. Logic: one call returns the target's next twelve
months of events and the last six months' occurred ones from the versioned calendar, each with its source, how it was read
and its labelled scenario probability, so a scenario branch and the answer can cite them.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from prophet_agent import events
from prophet_agent.runtime.runner import ArgumentRejected, Tool

ALLOWED = {"goal", "target", "months", "as_of"}


def _run(args: dict, _key: str) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    extra = sorted(set(args) - ALLOWED)
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: {sorted(ALLOWED)}")
    target = args.get("target")
    if target is None:
        from prophet_agent.research import driver_families as dfam
        goal = args.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            raise ArgumentRejected(f"give target (one of {list(events.TARGETS)}) or goal, the forecast asked for in words")
        target = events.target_of(dfam.detect(goal), dfam.place_of(goal))
        if target is None:
            raise ArgumentRejected("the goal matches none of the calendar's targets; give target explicitly or search the web")
    months = args.get("months", 12)
    if not isinstance(months, int) or isinstance(months, bool) or not 1 <= months <= 36:
        raise ArgumentRejected("months must be an integer from 1 to 36")
    try:
        as_of = date.fromisoformat(args["as_of"]) if args.get("as_of") else date.today()
    except ValueError:
        raise ArgumentRejected("as_of must be an ISO date") from None
    try:
        doc = events.load()
        ahead = events.upcoming(target, as_of, months, doc)
        behind = events.recent(target, as_of, 6, doc)
    except ValueError as exc:
        raise ArgumentRejected(str(exc)) from None
    return {"target": target, "as_of": as_of.isoformat(), "calendar_version": doc["calendar_version"], "ahead": ahead,
            "recent": behind, "branches": [e["scenario"] for e in ahead if (e.get("scenario") or {}).get("opens_branch")],
            "note": ("dates come from the sources listed on each event; an event read from a snippet is media or third-party "
                     "dated, not official; a branch's probability is labelled model, market, judgement or none (unknown). "
                     "Search for events the calendar lacks and name their source")}


def observe(result: dict) -> dict:
    def line(e: dict) -> str:
        out = (e.get("outcome") or {}).get("summary")
        return f"{e['start']} {e['title']} [{e['date_confidence']}]" + (f": {out}" if out else "")
    return {"target": result["target"], "calendar_version": result["calendar_version"],
            "ahead": [line(e) for e in result["ahead"]], "recent": [line(e) for e in result["recent"]],
            "branches": [b.get("branch_id") for b in result["branches"]], "note": result["note"]}


def event_calendar_tool() -> Tool:
    return Tool("event_calendar", _run, idempotent=True, title="Event calendar",
                activity="Reading the dated events ahead", observe=observe)


EVENT_CALENDAR_SPEC = {
    "name": "event_calendar",
    "title": "Event calendar",
    "activity": "Reading the dated events ahead",
    "description": "The versioned calendar of dated events that bear on one of the six panel targets: central-bank decisions "
                   "(RBA, FOMC), statistical releases, budgets, elections, trade deadlines, OPEC+ and football windows. Returns "
                   "the next months' events and the last six months' occurred ones, each with its source, date confidence "
                   "and scenario probability label. Use it to name the dated events behind scenarios; search for any it lacks.",
    "args": {"goal": "the forecast asked for, in words (target is read from it)",
             "target": f"optional, one of {list(events.TARGETS)}",
             "months": "optional integer 1 to 36, months ahead (default 12)",
             "as_of": "optional ISO date (default today)"},
}
