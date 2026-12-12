"""Replay the evaluator over the kept panel missions under two prompt versions and compare their verdicts.

    PYTHONPATH=src .venv/bin/python scripts/workflows/evaluator_replay.py --runs 20261212 --limit 40
    PYTHONPATH=src .venv/bin/python scripts/workflows/evaluator_replay.py --summary data/evaluator_replay/<file>.jsonl

Motivation vs Logic
Motivation: the owner chose (2026-12-12) to release the evaluator change (evaluator.v16: the checks that passed are given to it
as settled facts) as a new prompt version measured over the kept missions before the panel uses it. The panel would show a
worse evaluator only as partial missions an hour later.
Logic: a case is a finish the lead's evaluator judged with a written draft (a precompose:d0:i step beside eval:d0:i) in a
mission of the panel corpus. Its input is rebuilt with the current code from what was stored: the goal, the stored evidence up
to step i, the pages the mission read, and the draft. The old version (default evaluator.v15) gets the draft alone; the new
one (default evaluator.v16) gets the settled facts before it, as the goal loop gives them. Both are asked the same input with
the live model chain the API uses, one call at a time so the running panel keeps its share of the keys. The deterministic
checks on the draft label each case: "clean" when no blocking check fails and every figure is supported, "flagged" otherwise.
A refusal of a clean draft is the class the change targets; on a flagged draft both versions may refuse (the loop blocks it
anyway). Every verdict is written to data/evaluator_replay/<time>.jsonl as it arrives, and the summary counts refusals by
label and version and lists each case where the two versions disagree, with both reasons, for a person to review. The rebuilt
input approximates the live one (no compaction memory, evidence as finally stored); both versions get the same one.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from prophet_agent import corpus_check, panel_corpus, prompts  # noqa: E402
from prophet_agent.runtime import contracts, grounding  # noqa: E402
from prophet_agent.runtime import goal as G  # noqa: E402

OUT = ROOT / "data" / "evaluator_replay"


def cases(runs: list[str], limit: int) -> list[dict]:
    """Finishes with a written draft, newest round first."""
    out: list[dict] = []
    for path in sorted(panel_corpus.entries(), reverse=True):
        if runs and not any(path.parent.name.startswith(r) for r in runs):
            continue
        entry = panel_corpus.load(path)
        mission = entry.get("mission") or {}
        steps = {s.get("name"): s for s in mission.get("steps") or []}
        evidence = ((mission.get("answer") or {}).get("evidence") or []) if isinstance(mission.get("answer"), dict) else []
        for name, step in steps.items():
            if not str(name).startswith("eval:d0:"):
                continue
            i = int(name.rsplit(":", 1)[1])
            draft = (steps.get(f"precompose:d0:{i}") or {}).get("output")
            live = step.get("output") if isinstance(step.get("output"), dict) else {}
            if not isinstance(draft, str) or not draft.strip():
                continue
            history = []
            for h in evidence:
                if isinstance(h, dict) and isinstance(h.get("step"), int) and h["step"] > i:
                    break
                history.append(h)
            out.append({"id": f"{path.parent.name}/{path.name[:-8]}/{i}", "entry": path, "step": i, "draft": draft,
                        "history": history, "goal": str(mission.get("goal") or ""), "today": corpus_check._today(mission),
                        "pages": corpus_check.web_evidence(mission, entry), "live": live.get("verdict")})
            if len(out) >= limit:
                return out
    return out


def label(case: dict, run_root: Path) -> dict:
    hist, draft, goal = case["history"], case["draft"], case["goal"]
    blocking = contracts.blocking(G.prediction_quality.prediction_checks(hist, goal, draft)
                                  + contracts.check_answer(draft, hist, run_root=run_root, goal=goal))
    figures = grounding.unverified(draft, hist + case["pages"], goal, case["today"])
    return {"blocking": sorted({c["name"] for c in blocking}), "unsupported": figures[:8],
            "label": "clean" if not blocking and not figures else "flagged"}


def ask(brain, case: dict, version: str, run_root: Path) -> dict:
    saved = prompts.CURRENT["evaluator"]
    prompts.CURRENT["evaluator"] = version
    try:
        settled_map = (G.settled_checks(case["draft"], case["history"], case["goal"], case["today"], run_root=run_root,
                                        pages=case["pages"]) if G.evaluator_reads_settled(version) else {})
        settled = (G.SETTLED_HEADER + "\n" + "\n".join(f"- {k}: {v}" for k, v in settled_map.items())
                   if settled_map else "")
        context = (settled + "\n\n" if settled else "") + "Written answer to judge:\n" + case["draft"].strip()
        schema = G.eval_schema_for(version)
        messages = G._eval_messages(case["goal"], case["history"], G.Memo(), context)
    finally:
        prompts.CURRENT["evaluator"] = saved
    started = time.time()
    try:
        verdict = brain.decide(messages, schema, "eval")
    except Exception as exc:  # noqa: BLE001 - a failed call is recorded as such and the replay goes on
        return {"verdict": None, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "seconds": round(time.time() - started)}
    raw = verdict.get("verdict")
    verdict, dropped = G.drop_settled_gaps(verdict, set(settled_map))      # as the goal loop does after the call
    return {"verdict": verdict.get("verdict"), "raw_verdict": raw, "reason": str(verdict.get("reason") or "")[:600],
            "gaps": verdict.get("gaps") or [], "dropped": dropped,
            "seconds": round(time.time() - started), "settled_lines": settled.count("\n")}


def versions_in(rows: list[dict]) -> tuple[str, str] | None:
    """The two prompt versions a replay file compares, in the order they were asked, or None for an empty file."""
    for r in rows:
        names = [k for k in r if k.startswith("evaluator.v")]
        if len(names) == 2:
            return names[0], names[1]
    return None


def summary(rows: list[dict], old: str, new: str) -> str:
    lines = [f"{len(rows)} cases; old {old}, new {new}"]
    for lab in ("clean", "flagged"):
        sub = [r for r in rows if r["label"] == lab]
        for v in (old, new):
            got = [r[v]["verdict"] for r in sub if r.get(v)]
            lines.append(f"  {lab:7} {v}: {len(sub)} cases, not_met {got.count('not_met')}, met {got.count('met')}, "
                         f"errors {sum(1 for r in sub if (r.get(v) or {}).get('error'))}")
    for v in (old, new):
        refused = [r[v] for r in rows if (r.get(v) or {}).get("raw_verdict", (r.get(v) or {}).get("verdict")) == "not_met"]
        if any("gaps" in x for x in refused):
            typed = sum(1 for x in refused if x.get("gaps") or x.get("dropped"))
            dropped = sum(len(x.get("dropped") or []) for x in refused)
            turned = sum(1 for x in refused if x.get("verdict") == "met")
            lines.append(f"  {v}: {len(refused)} refusals, {typed} with typed gaps, {dropped} gaps dropped as settled, "
                         f"{turned} refusals that did not stand")
    diff = [r for r in rows if r.get(old, {}).get("verdict") != r.get(new, {}).get("verdict")]
    lines.append(f"  disagreements: {len(diff)}")
    for r in diff:
        lines.append(f"  - {r['id']} ({r['label']}, live {r['live']}): {old} {r[old].get('verdict')}, {new} {r[new].get('verdict')}")
        for v in (old, new):
            if r[v].get("reason"):
                lines.append(f"      {v}: {r[v]['reason'][:300]}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Replay the evaluator over kept panel missions under two prompt versions.")
    parser.add_argument("--runs", nargs="*", default=[], help="round folder prefixes (default all)")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--old", default="evaluator.v15")
    parser.add_argument("--new", default="evaluator.v16")
    parser.add_argument("--summary", help="print the summary of a finished replay file and stop")
    parser.add_argument("--resume", help="append to this replay file, skipping the cases it already holds (a replay cut off "
                                         "by a restart goes on where it stopped)")
    args = parser.parse_args(argv[1:])
    if args.summary:
        rows = [json.loads(line) for line in Path(args.summary).read_text(encoding="utf-8").splitlines() if line.strip()]
        old, new = versions_in(rows) or (args.old, args.new)
        print(summary(rows, old, new))
        return 0
    prompts.load(args.old), prompts.load(args.new)          # both versions exist and carry their own header
    from prophet_agent.api.app import default_brain_factory
    brain = default_brain_factory()
    todo = cases(args.runs, args.limit)
    OUT.mkdir(parents=True, exist_ok=True)
    out = Path(args.resume) if args.resume else OUT / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    rows = ([json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
            if args.resume and out.exists() else [])
    done = {r["id"] for r in rows}
    todo = [c for c in todo if c["id"] not in done]
    print(f"{len(todo)} cases ({len(done)} already in the file); writing {out}", flush=True)
    for case in todo:
        with tempfile.TemporaryDirectory(prefix="evalreplay-") as tmp:
            run_root = panel_corpus.materialise(panel_corpus.load(case["entry"]), Path(tmp))
            row = {"id": case["id"], "live": case["live"], **label(case, run_root)}
            for version in (args.old, args.new):
                row[version] = ask(brain, case, version, run_root)
        rows.append(row)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{row['id']} {row['label']}: {args.old} {row[args.old].get('verdict')}, "
              f"{args.new} {row[args.new].get('verdict')}", flush=True)
    print(summary(rows, args.old, args.new))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
