"""The research plan: what this question turns on, decided by the model at the start of a mission and stored.

Motivation vs Logic
Motivation (owner decision, 2026-12-22): the factors to research came from a domain picked by keywords, with a quota per topic, and
the harness sent researchers of its own to fill it. 744 finishes were refused on the quota, the research added afterwards was
used in the answer about half as often, and a question outside the listed domains had no route at all.
Logic: one schema-bound decision names the kind of question, the factors that matter and why, the ones set aside, and what a
complete answer shows. The planner works from it and the evaluator judges coverage against it. Code only carries it: it
adds no factor, counts no quota and starts no lane. The plan also names the closest data catalogue (or none) and the place,
which replaces the keyword match wherever a tool default depends on them. The step is stored, so a resumed run reads the
same plan; a mission stored without one falls back to the keyword match as before.
"""
from __future__ import annotations

from typing import Any

from prophet_agent.research import driver_families

QUESTION_TYPES = ("forecast", "explain", "compare", "consequences", "assess", "data_question", "other")
ORDERS = ("direct", "second_order", "knock_on")
CATALOGUES = ("none", *sorted(d for d in driver_families.DOMAINS if d != "general"))


def _s(n: int, why: str = "") -> dict[str, Any]:
    return {"type": "string", "maxLength": n, **({"description": why} if why else {})}


SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["question_type", "decision", "outside_research", "factors", "set_aside", "complete_when", "catalogue", "place"],
    "properties": {
        "question_type": {"type": "string", "enum": list(QUESTION_TYPES)},
        "decision": _s(500, "what the answer is for, in one sentence"),
        "outside_research": {"type": "boolean", "description": "true when sources beyond the person's own files are needed"},
        "factors": {"type": "array", "maxItems": 16, "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "lens", "order", "mechanism", "look_for"],
            "properties": {"name": _s(60, "short and distinct"),
                           "lens": _s(30, "economic, political, social or any other word that fits"),
                           "order": {"type": "string", "enum": list(ORDERS)},
                           "mechanism": _s(480, "how it reaches the outcome, in one or two short sentences"),
                           "look_for": _s(400, "the evidence that would show it, for or against, in one short sentence")}}},
        "set_aside": {"type": "array", "maxItems": 10, "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "why"],
            "properties": {"name": _s(60), "why": _s(300)}}},
        "workstreams": {"type": "array", "maxItems": 8, "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "question"],
            "properties": {"name": _s(40), "question": _s(450)}}},
        "complete_when": {"type": "array", "maxItems": 4, "items": _s(300),
                          "description": "what the person would need to learn to act, in their terms; no method or deliverable "
                                         "they did not ask for"},
        "catalogue": {"type": "string", "enum": list(CATALOGUES),
                      "description": "the ready-made data catalogue closest to the thing being measured, or none"},
        "place": _s(60, "the country or region the outcome is measured in, or an empty string"),
    },
}


def messages(goal: str, context: str, tools: list[str], today: str | None) -> list[dict]:
    from prophet_agent import prompts
    parts = [f"Question:\n{goal}", f"Today is {today}." if today else "", context.strip()[:6000],
             "Tools the analyst will have: " + ", ".join(tools)]
    return [{"role": "system", "content": prompts.current("strategist").text},
            {"role": "user", "content": "\n\n".join(p for p in parts if p)}]


def clean(plan: Any) -> dict:
    """The plan when it has the parts the rest reads, else {}: a mission without a usable plan runs as it did before."""
    if not isinstance(plan, dict) or plan.get("question_type") not in QUESTION_TYPES or not isinstance(plan.get("factors"), list):
        return {}
    return plan


def block(plan: dict) -> str:
    """The plan as the planner and the evaluator read it."""
    if not plan:
        return ""
    out = ["Research plan for this question (the agent's own working note, written before anything was looked up. The person did not "
           "ask for it, so nothing in it is a requirement; the lead may depart from it when the evidence says so):",
           f"- Kind of question: {plan['question_type']}. It serves: {plan.get('decision') or 'not stated'}"]
    for f in plan.get("factors") or []:
        out.append(f"- Factor: {f.get('name')} ({f.get('lens')}, {str(f.get('order')).replace('_', ' ')}): {f.get('mechanism')} "
                   f"Look for: {f.get('look_for')}")
    out += [f"- Set aside: {s.get('name')}: {s.get('why')}" for s in plan.get("set_aside") or []]
    out += [f"- Possible workstream: {w.get('name')}: {w.get('question')}" for w in plan.get("workstreams") or []]
    out += [f"- A reader would want to learn: {c}" for c in plan.get("complete_when") or []]
    return "\n".join(out)


def choose(goal: str, plan: dict) -> None:
    """Every later question about this goal's catalogue and place gets the model's choice, not the keyword match."""
    if plan:
        name = plan.get("catalogue") or "none"
        driver_families.choose(goal, "general" if name == "none" else name, str(plan.get("place") or ""))
    else:
        driver_families.choose(goal, None, "")
