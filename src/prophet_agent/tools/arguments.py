"""Argument names that mean the same thing across tools.

Near-identical tools name one thing differently (``limit`` in one search, ``max_results`` in another), and a planner that has
just used one calls the next the same way. The call is unambiguous, so it runs instead of being sent back to be reworded."""
from __future__ import annotations

SAME = (("limit", "max_results", "n_results", "num_results", "top_k"), ("query", "q", "search"), ("url", "link", "address"))


def settle(args: dict, allowed: set[str]) -> dict:
    """``args`` with each unknown name replaced by the one this tool uses, when exactly one meaning fits and it is not given."""
    out = dict(args)
    for name in [n for n in args if n not in allowed]:
        group = next((g for g in SAME if name in g), ())
        known = [n for n in group if n in allowed and n not in out]
        if len(known) == 1:
            out[known[0]] = out.pop(name)
    if "queries" not in allowed and "query" in allowed and "query" not in out and isinstance(out.get("queries"), list) \
            and len(out["queries"]) == 1:
        out["query"] = out.pop("queries")[0]
    return out
