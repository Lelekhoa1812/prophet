"""The two slots Jev earned in the experiments, with the exact question wording that was measured.

Motivation: the live experiments (docs/prophet/JEV_INTEGRATION.md) measured two uses against free baselines on Prophet's own
public passages: telling whether a passage states a claim with its figure (AUC 0.99; a check that only looks for the figure in
the passage scores 0.5 when the figure is attached to the wrong thing) and putting the passage that answers a question first
(MRR 0.74 against 0.52 for the word scorer). The wording of the question is part of what was measured, so it lives here once and
the experiments and the tools both use it. Changing it means re-running the experiments.

Logic: each function sends public text only, returns plain numbers, and never raises for a vendor fault: it returns what it could
get and says why the rest is missing, because the answer is an advisory second opinion and a mission must not depend on it.
"""
from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from prophet_agent.jev import client as jev

SUPPORT = 'The passage states: "{claim}"'
RELEVANCE = "The passage contains a figure that directly answers this question: {question}"
MAX_CLAIMS = 20
MAX_PASSAGES = 25
MAX_PASSAGE_CHARS = 6_000
WORKERS = 4


def support_questions(claims: list[str]) -> dict[str, dict]:
    return {f"c{i}": jev.noul(SUPPORT.format(claim=c)) for i, c in enumerate(claims)}


def relevance_question(question: str) -> dict[str, dict]:
    return {"q": jev.noul(RELEVANCE.format(question=question))}


def check_claims(passage: str, claims: list[str], *, ask: Callable[..., Any] | None = None) -> dict[str, Any]:
    """P(the passage states each claim), in the order given. One request for all claims."""
    ask = ask or jev.ask
    try:
        res = ask(passage, support_questions(claims), data_class="public")
    except jev.JevError as exc:
        return {"available": False, "reason": exc.code, "scores": None}
    return {"available": True, "model": res.model, "scores": [res.answers[f"c{i}"].value for i in range(len(claims))],
            "request_hash": res.request_hash, "input_tokens": res.input_tokens, "scrubbed": res.scrubbed}


def rank_passages(question: str, passages: list[str], *, ask: Callable[..., Any] | None = None, workers: int = WORKERS) -> dict[str, Any]:
    """P(each passage holds a figure that answers the question), in the order given, plus the order best first. Ties keep the
    input order. One request per passage, a few at a time. When any request fails the whole answer is withheld, because a ranking
    over some of the passages would mislead."""
    q = relevance_question(question)
    ask = ask or jev.ask

    def one(text: str):
        try:
            return ask(text, q, data_class="public")
        except jev.JevError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(passages)))) as pool:
        results = list(pool.map(one, passages))
    failed = [r for r in results if isinstance(r, jev.JevError)]
    if failed:
        return {"available": False, "reason": failed[0].code, "failed": len(failed), "scores": None, "order": None}
    scores = [r.answers["q"].value for r in results]
    order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
    digest = hashlib.sha256("".join(r.request_hash for r in results).encode()).hexdigest()[:16]
    return {"available": True, "model": results[0].model, "scores": scores, "order": order, "request_hash": digest,
            "input_tokens": sum(r.input_tokens for r in results), "scrubbed": sum(r.scrubbed for r in results)}
