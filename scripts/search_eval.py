#!/usr/bin/env python3
"""E1 search evaluation planner: what a live search comparison would run, and what it would cost.

Scope: docs/prophet/SEARCH_QUALITY_EVAL_SCOPE.md. This script only plans. It reads the E1 gold draft, lists the arms the
search code can be run with (the order it uses now, FreeRouter first, and each free backend alone), and counts the search
calls. It makes no search call and spends no FreeRouter quota. A live run is refused until the owner approves the live cost,
the repeats and the pass criterion (scope decisions 2 to 4).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLD = ROOT / "docs" / "prophet" / "search_eval" / "gold_draft.json"
REPEATS = 3
FREEROUTER = "freerouter"


def arms(free_backends: tuple[str, ...]) -> list[dict]:
    """The arms of the comparison. The first two are the order the code uses now; the rest run one free backend alone."""
    out = [{"name": "current order", "env": {}, "uses_freerouter": "possibly (asked last, when the free backends find nothing)"},
           {"name": "FreeRouter first", "env": {"PROPHET_FR_SEARCH": "first"}, "uses_freerouter": "yes, first"}]
    for backend in free_backends:
        out.append({"name": f"{backend} alone", "env": {"PROPHET_SEARCH_BACKENDS": backend}, "uses_freerouter": "no"})
    return out


def usable_items(path: Path = GOLD) -> list[dict]:
    return [item for item in json.loads(path.read_text(encoding="utf-8"))["items"] if item.get("usable")]


def plan(items: list[dict], free_backends: tuple[str, ...], repeats: int = REPEATS) -> dict:
    all_arms = arms(free_backends)
    return {
        "items": [{"id": i["id"], "topic": i["topic"], "gold_url": i["gold_url"]} for i in items],
        "arms": [{"name": a["name"], "freerouter": a["uses_freerouter"]} for a in all_arms],
        "repeats": repeats,
        "search_calls": len(items) * len(all_arms) * repeats,
        "arms_using_freerouter": sum(1 for a in all_arms if a["uses_freerouter"] != "no"),
    }


def main(argv: list[str] | None = None) -> int:
    from prophet_agent.research.search import DEFAULT_BACKENDS
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="plan only: list the items, arms and search calls")
    args = parser.parse_args(argv)
    if not args.dry_run:
        print("refused: a live search comparison needs the owner's approval of the live cost, the repeats and the pass "
              "criterion (SEARCH_QUALITY_EVAL_SCOPE.md decisions 2 to 4). Use --dry-run.", file=sys.stderr)
        return 2
    items = usable_items()
    if not items:
        print("no usable items in the E1 draft; nothing to plan")
        return 1
    p = plan(items, tuple(DEFAULT_BACKENDS))
    print(f"E1 items: {len(p['items'])} usable; arms: {len(p['arms'])} ({p['arms_using_freerouter']} of them may spend FreeRouter quota); "
          f"repeats: {p['repeats']}")
    for a in p["arms"]:
        print(f"  arm: {a['name']}  (FreeRouter: {a['freerouter']})")
    print(f"dry run: {p['search_calls']} search calls if run live. No search was made and no quota was spent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
