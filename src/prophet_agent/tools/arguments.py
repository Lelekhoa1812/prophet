"""Argument names that mean the same thing across tools.

Near-identical tools name one thing differently (``limit`` in one search, ``max_results`` in another), and a planner that has
just used one calls the next the same way. The call is unambiguous, so it runs instead of being sent back to be reworded."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

SAME = (("to", "recipient"), ("limit", "max_results", "n_results", "num_results", "top_k"), ("query", "q", "search", "question"), ("url", "link", "address"))


def settle(args: dict, allowed: set[str]) -> dict:
    """``args`` with each unknown name replaced by the one this tool uses, when exactly one meaning fits and it is not given."""
    out = dict(args)
    for name in [n for n in args if n not in allowed]:
        group = next((g for g in SAME if name in g), ())
        known = [n for n in group if n in allowed and n not in out]
        if len(known) == 1:
            out[known[0]] = out.pop(name)
    if "queries" not in allowed and "query" in allowed and "query" not in out and isinstance(out.get("queries"), list) \
            and out["queries"]:
        first = out["queries"][0]
        if isinstance(first, str) and first.strip():
            # Live EPL 84cdd371 (2026-12-28): web_search was sent several queries. The first angle is searched.
            if len(out["queries"]) == 1:
                out["query"] = out.pop("queries")[0]
            else:
                out["query"] = first
    if "url" in allowed and "url" not in out and isinstance(out.get("urls"), list) and out["urls"]:
        first = out["urls"][0]
        if isinstance(first, str) and first.strip():
            # Live GPR 4f08ce3b (2026-12-28): web_fetch was sent urls. The first address is the page.
            if len(out["urls"]) == 1:
                out["url"] = out.pop("urls")[0]
            else:
                out["url"] = first
    if "symbol" in allowed and "symbol" not in out and "symbols" not in allowed and isinstance(out.get("symbols"), list) \
            and len(out["symbols"]) == 1:
        out["symbol"] = out.pop("symbols")[0]
    if "query" not in allowed and "queries" in allowed and "queries" not in out:
        asked = next((n for n in ("query", "question", "q", "search") if n not in allowed and isinstance(out.get(n), str)), None)
        if asked:
            out["queries"] = [out.pop(asked)]
    if "queries" in allowed and isinstance(out.get("queries"), list):
        # Mission BTC (2026-12-22): [{"query": "...", "recency": "month"}] was refused as "each query must be a non-empty string".
        out["queries"] = [q["query"] if isinstance(q, dict) and isinstance(q.get("query"), str) else q for q in out["queries"]]
    return out


def forgiving(tool: Any, allowed: set[str]) -> Any:
    """A tool that only looks something up or fetches it, run without the arguments it does not have; the result says which.

    Motivation vs Logic
    Motivation (2026-12-22): a search or a download was refused for an extra word such as ``interval`` or ``max_passages``, and the
    planner sent the same call again reworded. 160 calls in the stored missions were spent on that.
    Logic: nothing is changed by such a call, so the useful part runs and the note lets the planner see what had no effect. A tool
    that models or simulates keeps its refusal: there an ignored argument would change what the figure means."""
    def run(args: Any, key: str) -> Any:
        if not isinstance(args, dict):
            return tool.fn(args, key)
        args = settle(args, allowed)
        ignored = sorted(str(n) for n in set(args) - allowed)
        out = tool.fn({k: v for k, v in args.items() if k in allowed}, key)
        if ignored and isinstance(out, dict):
            out = {**out, "ignored_arguments": f"{', '.join(ignored)}: not an argument of {tool.name}, so it had no effect. "
                                               f"It takes: {', '.join(sorted(allowed))}"}
        return out
    return replace(tool, fn=run)
