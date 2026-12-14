#!/usr/bin/env python3
"""G2 measurement harness: how far a second and third judgement pass would move the scenario probabilities.

Scope: docs/prophet/JUDGEMENT_RUNS_SCOPE.md (option A, measure first; no delivered number changes).

Unit (owner's choice, 2026-12-15): a fresh judgement pass. For each stored mission whose newest scenario_forecast has judgement
rows, the model is asked three times for scenario probabilities and shifts, from the stored evidence only. The stored
probabilities and the stored reasons are NOT shown to the model, so a pass cannot copy them. The result is a spread measurement
of a re-judgement. It is not a replay of the planner's own step, and nothing delivered changes.

Modes:
  --dry-run  list the missions and count the calls. Makes no model call.
  --live     run the passes and write one scratch JSON file under data/judgement_spread/. Makes model calls.
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "panel_corpus"
OUT_DIR = ROOT / "data" / "judgement_spread"
REPEATS = 3
EVIDENCE_CHARS_PER_ITEM = 1500
EVIDENCE_CHARS_TOTAL = 40000

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "scenarios": {
            "type": "array",
            "maxItems": 6,
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "probability": {"type": "number", "minimum": 0, "maximum": 1},
                    "shift_pct": {"type": "number"},
                },
                "required": ["name", "probability", "shift_pct"],
            },
        }
    },
    "required": ["scenarios"],
}


def judgement_scenarios(entry: dict) -> list[dict]:
    """The newest scenario_forecast's judgement rows, or [] when the mission has none."""
    history = (entry.get("mission", {}).get("answer") or {}).get("evidence") or []
    calls = [h for h in history if h.get("tool") == "scenario_forecast"]
    if not calls:
        return []
    return [s for s in (calls[-1].get("args") or {}).get("scenarios", []) if s.get("probability_source") == "judgement"]


def candidates(limit: int) -> list[dict]:
    out = []
    for path in sorted(glob.glob(str(CORPUS / "*" / "*.json.gz"))):
        entry = json.load(gzip.open(path, "rt", encoding="utf-8"))
        rows = judgement_scenarios(entry)
        if not rows:
            continue
        mission = entry.get("mission") or {}
        history = (mission.get("answer") or {}).get("evidence") or []
        out.append({"path": path, "run": Path(path).parent.name, "mission": Path(path).name.split(".")[0],
                    "goal": str(mission.get("goal") or "")[:80], "judgement_rows": len(rows),
                    "history_steps": len(history)})
        if len(out) >= limit:
            break
    return out


def evidence_text(history: list[dict]) -> str:
    """The stored evidence, minus the scenario call itself, each result cut to a fixed size and the whole to a fixed size."""
    parts: list[str] = []
    for h in history:
        if h.get("tool") == "scenario_forecast":
            continue
        label = h.get("tool") or h.get("kind") or "step"
        body = json.dumps(h.get("result", h.get("report", "")), ensure_ascii=False, default=str)
        parts.append(f"[{label}] {body[:EVIDENCE_CHARS_PER_ITEM]}")
    text = "\n".join(parts)
    return text[:EVIDENCE_CHARS_TOTAL]


def judge_messages(goal: str, names: list[str], evidence: str) -> list[dict]:
    """Messages for one fresh judgement pass. The stored probabilities and reasons are deliberately absent."""
    system = ("You judge scenario probabilities for a forecast. Use only the evidence given. Give each named scenario a "
              "probability between 0 and 1 for the forecast horizon, and a shift in per cent of the base median. The rest of "
              "the probability is the base case, so the probabilities need not sum to 1. Reply as JSON only.")
    user = (f"Goal:\n{goal}\n\nScenarios to judge (names only):\n" + "\n".join(f"- {n}" for n in names)
            + f"\n\nEvidence:\n{evidence}")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def spread(passes: list[dict[str, Any]], stored: list[dict]) -> dict[str, Any]:
    """Per scenario: the stored value, each pass's value and the range across passes, for probability and shift_pct."""
    by_name: dict[str, dict[str, Any]] = {}
    for s in stored:
        by_name[s["name"]] = {"stored_probability": s.get("probability"), "stored_shift_pct": s.get("shift_pct"),
                              "probability": [], "shift_pct": []}
    for p in passes:
        for s in p.get("scenarios", []):
            row = by_name.get(s.get("name"))
            if row is None:
                continue
            row["probability"].append(s.get("probability"))
            row["shift_pct"].append(s.get("shift_pct"))
    out = {}
    for name, row in by_name.items():
        probs = [x for x in row["probability"] if x is not None]
        shifts = [x for x in row["shift_pct"] if x is not None]
        out[name] = {
            "stored_probability": row["stored_probability"],
            "stored_shift_pct": row["stored_shift_pct"],
            "probability_passes": row["probability"],
            "probability_range": round(max(probs) - min(probs), 4) if probs else None,
            "probability_sd": round(statistics.pstdev(probs), 4) if len(probs) > 1 else None,
            "shift_pct_passes": row["shift_pct"],
            "shift_pct_range": round(max(shifts) - min(shifts), 4) if shifts else None,
        }
    return out


def measure(entry: dict, brain: Any) -> dict[str, Any]:
    """Run REPEATS fresh judgement passes for one stored mission and return its spread."""
    stored = judgement_scenarios(entry)
    names = [s["name"] for s in stored]
    history = (entry.get("mission", {}).get("answer") or {}).get("evidence") or []
    messages = judge_messages(str((entry.get("mission") or {}).get("goal") or ""), names, evidence_text(history))
    passes = []
    for i in range(REPEATS):
        reply = brain.decide(messages, JUDGE_SCHEMA, f"judge_pass_{i + 1}")
        passes.append(reply)
    return {"names": names, "passes": passes, "spread": spread(passes, stored)}


def run_live(picks: list[dict], brain: Any) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for p in picks:
        entry = json.load(gzip.open(p["path"], "rt", encoding="utf-8"))
        key = f"{p['run']}/{p['mission']}"
        results[key] = measure(entry, brain)
        print(f"{key}: {len(results[key]['names'])} scenario(s) measured over {REPEATS} passes", flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="plan only: list the missions and the calls (no model call)")
    mode.add_argument("--live", action="store_true", help="run the fresh judgement passes and write a scratch file")
    parser.add_argument("--missions", type=int, default=5, help="how many missions to measure (suggested: 5)")
    args = parser.parse_args()
    picks = candidates(args.missions)
    if not picks:
        print("no stored mission has a judgement scenario; nothing to measure")
        return 1
    calls = len(picks) * REPEATS
    for p in picks:
        print(f"{p['run']}/{p['mission']}: {p['judgement_rows']} judgement row(s), {p['history_steps']} evidence steps, "
              f"goal: {p['goal']}")
    if args.dry_run:
        print(f"dry run: {len(picks)} mission(s), {REPEATS} fresh judgement passes each = {calls} model calls if run live. "
              "No model call was made.")
        return 0
    from prophet_agent.api.app import default_brain_factory
    brain = default_brain_factory()
    started = time.time()
    results = run_live(picks, brain)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"g2_fresh_pass_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out_path.write_text(json.dumps({"unit": "fresh judgement pass over stored evidence", "repeats": REPEATS,
                                    "missions": [p["run"] + "/" + p["mission"] for p in picks],
                                    "seconds": round(time.time() - started, 1), "results": results},
                                   indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
