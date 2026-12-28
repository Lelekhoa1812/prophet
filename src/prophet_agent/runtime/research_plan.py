"""The research plan: what this question turns on, decided by the model at the start of a mission and stored.

Motivation vs Logic
Motivation (owner decision, 2026-12-22): the factors to research came from a domain picked by keywords, with a quota per topic, and
the harness sent researchers of its own to fill it. 744 finishes were refused on the quota, the research added afterwards was
used in the answer about half as often, and a question outside the listed domains had no route at all.
Logic: one schema-bound decision names the kind of question, the factors that matter and why, and the ones set aside. It does not
say when the answer is complete: that field filled with models, scenario trees and dashboards nobody asked for, and the judge then
refused a good gold answer five times for lacking them (2026-12-22). The planner works from it and the evaluator judges coverage against it. Code only carries it: it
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
    "required": ["question_type", "decision", "measured", "outside_research", "factors", "set_aside", "catalogue", "place"],
    "properties": {
        "question_type": {"type": "string", "enum": list(QUESTION_TYPES)},
        "decision": _s(500, "what the answer is for, in one sentence"),
        "measured": {
            "type": "object", "additionalProperties": False, "required": ["what", "a_number", "where"],
            "description": "what the question asks about the future of, or about, in one line",
            "properties": {
                "what": _s(160, "the thing itself; a number with its unit and area, as its publisher names it"),
                "a_number": {"type": "boolean",
                             "description": "true when the thing is a number: a price, a rate, a share, a count, how large or how bad. "
                                            "false when it is who wins or whether something happens"},
                "where": _s(200, "who publishes them, or an empty string")}},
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


def measured(plan: dict) -> str:
    """What the plan says is being forecast, when its past values can be looked up; "" otherwise.

    Mission EVSHARE (2026-12-23): the electric share of new cars in 2027 was put at 14.5 per cent and accepted, while monthly reports
    had it at 25 per cent the month before. Five researchers had studied the forces and nobody had looked up the figure itself:
    the checklist called its history optional for any question researched from outside. Whether there is one to look up is the
    model's to say, in the plan: a word match cannot tell a car share, which has one, from the winner of an election."""
    m = plan.get("measured") if isinstance(plan, dict) else None
    # Deep research (2026-12-23): any question whose answer is a number with a published history is looked up first, not
    # only a forecast: a "why did X rise" question needs X's current value as much as a forecast does.
    if not isinstance(plan, dict) or not isinstance(m, dict) or m.get("a_number") is not True:
        return ""
    return " ".join(str(m.get("what") or "").split()).rstrip(".")


def block(plan: dict) -> str:
    """The plan as the planner and the evaluator read it."""
    if not plan:
        return ""
    out = ["Research plan for this question (the agent's own working note, written before anything was looked up. The person did not "
           "ask for it, so nothing in it is a requirement; the lead may depart from it when the evidence says so):",
           f"- Kind of question: {plan['question_type']}. It serves: {plan.get('decision') or 'not stated'}"]
    if what := measured(plan):
        verb = "Being forecast" if plan["question_type"] == "forecast" else "Being measured"
        out.append(f"- {verb}: {what}. Its past values are published"
                   + (f" (from memory: {plan['measured'].get('where')}; it may have moved, ended or been replaced since)"
                      if plan["measured"].get("where") else "")
                   + ": where it stands now and how it has moved come before the forces acting on it")
    factors = plan.get("factors") or []
    if plan.get("question_type") == "consequences" and not factors:
        out.append("- This consequences plan listed no factors. Transmission routes, including second-order and knock-on "
                   "effects, are still open. That is a note, not a requirement.")
    for f in factors:
        out.append(f"- Factor: {f.get('name')} ({f.get('lens')}, {str(f.get('order')).replace('_', ' ')}): {f.get('mechanism')} "
                   f"Look for: {f.get('look_for')}")
    out += [f"- Set aside: {s.get('name')}: {s.get('why')}" for s in plan.get("set_aside") or []]
    out += [f"- Possible workstream: {w.get('name')}: {w.get('question')}" for w in plan.get("workstreams") or []]
    return "\n".join(out)


def choose(goal: str, plan: dict) -> None:
    """Every later question about this goal's catalogue and place gets the model's choice, not the keyword match."""
    if plan:
        name = plan.get("catalogue") or "none"
        driver_families.choose(goal, "general" if name == "none" else name, str(plan.get("place") or ""))
    else:
        driver_families.choose(goal, None, "")
