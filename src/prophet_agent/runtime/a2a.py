"""The lead-to-sub-agent brief and the sub-agent-to-lead report (Mission 17).

Motivation vs Logic
Motivation: a lane survey of 69 sub-agents found 4 met. A sub-agent's brief was a task line, a "return" line and boundaries;
nothing said what counted as done, which decisions were already made, or what budget and stop rules applied, and the report
back was free text plus a status the lead could not check. Anthropic's multi-agent research system names the brief's parts
(objective, output format, tools and sources, boundaries); its harness work and the MAST failure study both put the
verification of "done" with the parent, against evidence, not with the child's own claim. A2A v1.0 has no partial state: an
incomplete result is a completed task whose artifacts say what is missing.
Logic: the brief carries numbered done-when criteria (C1..Cn), the person's decisions verbatim, scope, and the budget with
its stop rules. The sub-agent's evaluator marks each criterion met, not_met or unavailable and cites the steps that show it;
code keeps a mark only when the cited steps are real tool results of this agent (a failed call counts as an attempt for
unavailable), so a claim without evidence reads as open. The report maps the outcome to an A2A TaskState name and states the
criteria, the files, the budget used and the id to resume by. Everything here is derived from stored values, so a replay
builds the same brief and report.
"""
from __future__ import annotations

import re
from typing import Any

MAX_CRITERIA = 6
CRITERION_CHARS = 240

# Fields the lead may add to a delegation, a parallel task or a lane (all optional, so an older plan stays valid).
BRIEF_FIELDS: dict[str, Any] = {
    "why": {"type": "string", "maxLength": 300,
            "description": "What this decides in your answer: what you would say differently if it came back one way or the other."},
    # Comparison runs of 2026-12-22: nearly every criterion was a collection target ("monthly table complete", "profiles for all 10+
    # players"). Part of each was not public, so useful reports came back partial and the same checklist was sent out again.
    "done_when": {"type": "array", "maxItems": MAX_CRITERIA, "items": {"type": "string", "maxLength": CRITERION_CHARS},
                  "description": "What will be known, each as a question answered: 'whether net migration is rising or falling, by "
                                 "roughly how much, and why'. Not a table, a list or a source to complete: part of it may not be "
                                 "published. Two or three are enough."},
}

# What the sub-agent's evaluator returns for each criterion.
CRITERIA_SCHEMA: dict[str, Any] = {
    "type": "array", "maxItems": MAX_CRITERIA, "items": {
        "type": "object", "required": ["id", "status"], "additionalProperties": False,
        "properties": {"id": {"type": "string", "maxLength": 4},
                       "status": {"type": "string", "enum": ["met", "not_met", "unavailable"]},
                       "evidence": {"type": "string", "maxLength": 200}}}}

DEFAULT_CRITERION = "The return asked for above is written, and each figure in it was printed by one of your own tool calls."

# A2A v1.0 TaskState names (ProtoJSON). Prophet's own status stays alongside; this is the name a reader of the protocol knows.
A2A_STATES = {
    "met": "TASK_STATE_COMPLETED", "partial": "TASK_STATE_COMPLETED", "budget": "TASK_STATE_COMPLETED",
    "not_met": "TASK_STATE_FAILED", "stalled": "TASK_STATE_FAILED", "impossible": "TASK_STATE_REJECTED",
    "failed": "TASK_STATE_FAILED", "outcome_unknown": "TASK_STATE_FAILED", "cancelled": "TASK_STATE_CANCELED",
    "checkpoint": "TASK_STATE_WORKING", "running": "TASK_STATE_WORKING", "waiting_user": "TASK_STATE_INPUT_REQUIRED",
}

_STEP = re.compile(r"\bsteps?\s+(\d+(?:\s*(?:,|and|-|to)\s*\d+)*)", re.I)


def criteria(spec: dict) -> list[dict]:
    """The brief's numbered criteria: the lead's done_when, or one default criterion from the return it asked for."""
    raw = spec.get("done_when") if isinstance(spec.get("done_when"), list) else []
    items = [" ".join(str(x).split())[:CRITERION_CHARS] for x in raw if str(x).strip()][:MAX_CRITERIA]
    return [{"id": f"C{k + 1}", "text": t} for k, t in enumerate(items or [DEFAULT_CRITERION])]


def brief_sections(spec: dict, decisions: list[str], budget: dict) -> list[str]:
    """The brief's parts after the task line: why, done-when, decisions, budget and stop rules."""
    parts = []
    if str(spec.get("why") or "").strip():
        parts.append("Why it matters: " + " ".join(str(spec["why"]).split())[:300])
    crit = criteria(spec)
    parts.append("Done when (your final verdict marks each id met, not_met or unavailable and names the steps of your own "
                 "tool calls that show it; unavailable needs the steps that tried and failed):\n"
                 + "\n".join(f"{c['id']}. {c['text']}" for c in crit))
    if decisions:
        parts.append("Decisions the person already made (honour them; do not reopen them):\n" + "\n".join(decisions[:12]))
    steps, parts_cap = budget.get("steps"), budget.get("parts")
    more = ("more parts follow while each part finds new results" if parts_cap is None
            else f"up to {parts_cap} more part(s) while each part finds new results" if parts_cap else "no further parts")
    parts.append(f"Budget and stop rules: {steps} steps per part, {more}. A call you already made is answered from its stored "
                 f"result and costs nothing; {budget.get('repeat_run', 2)} such repeats with nothing new between them count as "
                 "a stall. Finish when every criterion is met or shown unavailable; do not stop earlier, and do not keep "
                 "searching for a source after real tries show it is not published or cannot be read.")
    return parts


def _cited_steps(evidence: str) -> set[int]:
    out: set[int] = set()
    for m in _STEP.finditer(evidence or ""):
        nums = [int(n) for n in re.findall(r"\d+", m.group(1))]
        if re.search(r"-|to", m.group(1)) and len(nums) == 2 and 0 < nums[1] - nums[0] <= 40:
            out.update(range(nums[0], nums[1] + 1))
        else:
            out.update(nums)
    return out


def _own_tool(history: list[dict], n: int) -> dict | None:
    if 1 <= n <= len(history):
        h = history[n - 1]
        if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded"):
            return h
    return None


def check_criteria(spec: dict, given: Any, history: list[dict], *, run_status: str | None = None,
                   unsourced: bool = False) -> list[dict]:
    """Each criterion with the status the evidence supports. ``met`` stands when a cited step is a successful tool call of the
    agent's own; ``unavailable`` stands when the cited steps are calls of its own (failed ones count: they are the tries).
    Anything else, or no mark at all, is ``open``. The lead reads this, not the bare claim."""
    marks = {str(g.get("id") or "").strip().upper(): g for g in (given if isinstance(given, list) else []) if isinstance(g, dict)}
    out = []
    derived = False
    for c in criteria(spec):
        g = marks.get(c["id"], {})
        status, evidence = str(g.get("status") or ""), " ".join(str(g.get("evidence") or "").split())[:200]
        steps = [h for n in sorted(_cited_steps(evidence)) if (h := _own_tool(history, n)) is not None]
        ok = [h for h in steps if "result" in h and not h.get("error") and not h.get("repeat_of")
              and not (isinstance(h.get("result"), dict) and h["result"].get("ok") is False)]
        if status == "met" and ok:
            final = "met"
        elif status == "unavailable" and steps:
            final = "unavailable"
        elif status == "not_met":
            final = "not_met"
        elif _derived_default(spec, c, run_status, unsourced) and (own := _last_own_ok(history)) is not None:
            # The default criterion (no done_when was set) is the run's own finish: the answer was written and every figure in
            # it was printed by the agent's own calls, which the run has already checked. Panel round 20261206-160415: no
            # agent marked it, so every report read "incomplete", met agents included.
            final, evidence, derived = "met", f"step {own}", True
        else:
            final = "open"
        out.append({**c, "status": final, **({"evidence": evidence} if evidence else {}),
                    **({"claimed": status} if status and status != final else {}),
                    **({"derived": True} if derived else {})})
        derived = False
    return out


def _derived_default(spec: dict, c: dict, run_status: str | None, unsourced: bool) -> bool:
    return run_status == "met" and not unsourced and not spec.get("done_when") and c["id"] == "C1" \
        and c["text"] == DEFAULT_CRITERION


def _last_own_ok(history: list[dict]) -> int | None:
    """The 1-based position of the agent's own last successful, non-repeated tool call, or None."""
    for n in range(len(history), 0, -1):
        h = history[n - 1]
        if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded") and "result" in h and not h.get("error") \
                and not h.get("repeat_of") and not (isinstance(h.get("result"), dict) and h["result"].get("ok") is False):
            return n
    return None


def outcome(checked: list[dict]) -> str:
    """completed: every criterion met. completed_with_limits: every one met or unavailable. incomplete: any other."""
    states = {c["status"] for c in checked}
    if states <= {"met"}:
        return "completed"
    if states <= {"met", "unavailable"}:
        return "completed_with_limits"
    return "incomplete"


def report(status: str, agent_id: str, checked: list[dict], files: list[str], budget_used: dict) -> dict:
    """The structured part of a sub-agent's report to the lead."""
    # Mission 17 (review): an unknown status fails closed (A2A's UNSPECIFIED, not COMPLETED), and only a finished task gets an
    # outcome from its criteria; a task still working says so.
    state = A2A_STATES.get(status, "TASK_STATE_UNSPECIFIED")
    if state in ("TASK_STATE_WORKING", "TASK_STATE_INPUT_REQUIRED", "TASK_STATE_UNSPECIFIED"):
        result = "working" if state != "TASK_STATE_UNSPECIFIED" else "unknown"
    elif state in ("TASK_STATE_FAILED", "TASK_STATE_CANCELED", "TASK_STATE_REJECTED"):
        result = "failed"
    else:
        result = outcome(checked)
    return {"protocol": "prophet.a2a/1", "task_id": agent_id, "state": state, "outcome": result,
            "criteria": [{k: c[k] for k in ("id", "text", "status", "evidence", "claimed", "derived") if k in c} for c in checked],
            "artifacts": files[:30], "budget_used": budget_used, "resume": agent_id}
