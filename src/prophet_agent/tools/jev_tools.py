"""jev_check_claims and jev_rank_passages: advisory second opinions from the Jev decision model, off unless switched on.

Motivation vs Logic
Motivation: the experiments in docs/prophet/JEV_INTEGRATION.md found two uses where Jev beat a free check on Prophet's own
passages: whether a passage states a claim with its figure, and which passage answers a question. They also found it must not
set scenario probabilities. Logic: the tools return probabilities for the planner to weigh; no gate reads them, the deterministic
figure check and the word scorer stay authoritative, and a vendor fault returns available=false instead of failing the step.
The tools exist only when PROPHET_JEV_TOOLS=1 and a key is set, so a default mission never sees them.
"""
from __future__ import annotations

from typing import Any

from prophet_agent.jev import client as jev
from prophet_agent.jev import slots
from prophet_agent.runtime.runner import ArgumentRejected, Tool

ADVICE = ("advisory only: a second opinion on public text, not a source and not a check that passes or fails a figure; "
          "keep the deterministic figure check and cite the passage itself")


def enabled() -> bool:
    """On only when the owner set PROPHET_JEV_TOOLS=1 (in the environment or .env) and a key is present."""
    from prophet_agent.jev.client import _env  # the same .env reader the client uses
    return _env().get("PROPHET_JEV_TOOLS", "0").strip() == "1" and jev.configured()


def _strings(args: dict, name: str, lo: int, hi: int, per_lo: int, per_hi: int) -> list[str]:
    value = args.get(name)
    if not isinstance(value, list) or not (lo <= len(value) <= hi) or not all(isinstance(v, str) for v in value):
        raise ArgumentRejected(f"{name} must be a list of {lo} to {hi} strings")
    for v in value:
        if not per_lo <= len(v.strip()) <= per_hi:
            raise ArgumentRejected(f"every item of {name} must be {per_lo} to {per_hi} characters")
    return [v.strip() for v in value]


def _check_claims(args: dict, _key: str) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    extra = sorted(set(args) - {"passage", "claims"})
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: ['claims', 'passage']")
    passage = args.get("passage")
    if not isinstance(passage, str) or not 40 <= len(passage.strip()) <= jev.MAX_STATE_CHARS:
        raise ArgumentRejected(f"passage must be text of 40 to {jev.MAX_STATE_CHARS} characters, taken from a page this mission read")
    claims = _strings(args, "claims", 1, slots.MAX_CLAIMS, 10, 400)
    out = slots.check_claims(passage.strip(), claims)
    out["claims"] = claims
    out["advice"] = ADVICE
    return out


def _rank_passages(args: dict, _key: str) -> dict[str, Any]:
    if not isinstance(args, dict):
        raise ArgumentRejected("the arguments must be an object")
    extra = sorted(set(args) - {"question", "passages"})
    if extra:
        raise ArgumentRejected(f"unknown arguments {extra}; allowed: ['passages', 'question']")
    question = args.get("question")
    if not isinstance(question, str) or not 10 <= len(question.strip()) <= 600:
        raise ArgumentRejected("question must be 10 to 600 characters")
    passages = _strings(args, "passages", 2, slots.MAX_PASSAGES, 40, slots.MAX_PASSAGE_CHARS)
    out = slots.rank_passages(question.strip(), passages)
    out["advice"] = ADVICE
    return out


def jev_tool_pairs() -> list[tuple[Tool, dict]]:
    if not enabled():
        return []
    return [(Tool("jev_check_claims", _check_claims, idempotent=True, effect="sends"), CHECK_CLAIMS_SPEC),
            (Tool("jev_rank_passages", _rank_passages, idempotent=True, effect="sends"), RANK_PASSAGES_SPEC)]


CHECK_CLAIMS_SPEC = {
    "name": "jev_check_claims",
    "title": "Claim check",
    "activity": "Asking Jev whether the passage states each claim",
    "description": "A second opinion on whether a passage that this mission read states each claim with its figures: one "
                   "probability per claim (above 0.5 means the passage likely says it). It catches a figure attached to the "
                   "wrong thing, which a check that only looks for the number cannot. Advisory: it does not replace the figure "
                   "check, and a result with available=false means the service did not answer.",
    "args": {"passage": "the page text, 40 to 80000 characters, as the mission read it",
             "claims": "list of 1 to 20 claim sentences, each 10 to 400 characters, with their figures"},
}

RANK_PASSAGES_SPEC = {
    "name": "jev_rank_passages",
    "title": "Passage ranking",
    "activity": "Asking Jev which passage answers the question",
    "description": "A second opinion on which of several passages holds the figure that answers a question: one probability "
                   "per passage in the order given, and the order best first. Advisory: use it to choose which passages to "
                   "read or quote; the passage itself is the source. A result with available=false means the service did not "
                   "answer.",
    "args": {"question": "the question the passages should answer, 10 to 600 characters",
             "passages": "list of 2 to 25 passage texts, each 40 to 6000 characters"},
}
