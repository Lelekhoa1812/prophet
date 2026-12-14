#!/usr/bin/env python3
"""G2 measurement harness: how far a second and third judgement pass would move the scenario probabilities.

Scope: docs/prophet/JUDGEMENT_RUNS_SCOPE.md (option A, measure first; no delivered number changes).

This script only plans. It reads the panel corpus, picks completed missions whose newest scenario_forecast has judgement rows,
and reports the calls a live measurement would make. It makes no model call. The live pass is not written yet: it needs the
owner's approval of the spend (about three judgement calls per mission) and of the unit (the planner's scenario decision,
repeated from the stored history), so running it without --dry-run exits with an error.
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "panel_corpus"
REPEATS = 3


def candidates(limit: int) -> list[dict]:
    out = []
    for path in sorted(glob.glob(str(CORPUS / "*" / "*.json.gz"))):
        entry = json.load(gzip.open(path, "rt", encoding="utf-8"))
        mission = entry.get("mission") or {}
        history = (mission.get("answer") or {}).get("evidence") or []
        calls = [h for h in history if h.get("tool") == "scenario_forecast"]
        if not calls:
            continue
        judgement = [s for s in (calls[-1].get("args") or {}).get("scenarios", []) if s.get("probability_source") == "judgement"]
        if not judgement:
            continue
        out.append({"run": Path(path).parent.name, "mission": Path(path).name.split(".")[0],
                    "goal": str(mission.get("goal") or "")[:80], "judgement_rows": len(judgement),
                    "history_steps": len(history)})
        if len(out) >= limit:
            break
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="plan only: list the missions and the calls (no model call)")
    parser.add_argument("--missions", type=int, default=5, help="how many missions to measure (suggested: 5)")
    args = parser.parse_args()
    if not args.dry_run:
        print("refused: the live measurement needs the owner's approval of the spend and the unit. Use --dry-run.", file=sys.stderr)
        return 2
    picks = candidates(args.missions)
    if not picks:
        print("no stored mission has a judgement scenario; nothing to measure")
        return 1
    calls = len(picks) * REPEATS
    for p in picks:
        print(f"{p['run']}/{p['mission']}: {p['judgement_rows']} judgement row(s), {p['history_steps']} evidence steps, "
              f"goal: {p['goal']}")
    print(f"dry run: {len(picks)} mission(s), {REPEATS} repeated judgement passes each = {calls} model calls if run live. "
          "No model call was made.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
