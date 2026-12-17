"""Calibrate the goal loop's model evaluator (the LLM judge) against labelled cases (judgement gap O1, 2026-12-17).

The evaluator decides whether a run's answer meets its goal (verdict met, not_met or impossible). Its own input is not stored,
so each case pairs what the stored run delivered with the evaluator's last verdict on that run:

  goal, done_when (the brief's completion criteria), the delivered answer  -> seen by labellers, blind to the verdict
  the evaluator's last verdict, its reason                                  -> held back until scoring

`build` writes the cases and blind case files. No model is called. Labels are written by a reviewer (an agent or the owner)
into a labels file, one label per case with a reason that cites the answer. `score` compares the evaluator with the labels.
A live judge run is not part of this script yet: it needs the owner's approval of the judge and its spend.

    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py build --per-class 15
    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py score data/judge_calibration/labels.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "panel_corpus"
OUT = ROOT / "data" / "judge_calibration"
LABELS = {"met", "not_met", "cannot_judge"}


LEAD_EVAL = re.compile(r"^eval2?:d\d+:\d+$")   # the lead's evaluator: eval:d<n>:<i>, or eval2 after a question; sub-agents carry a dot


def _evaluator_steps(steps: list[dict]) -> list[dict]:
    """The lead's evaluator steps only. Sub-agents' evaluators (tags such as d1.a13) judge their own lanes, not the answer."""
    return [s for s in steps if LEAD_EVAL.match(str(s.get("name", ""))) and isinstance(s.get("output"), dict)]


def _done_when(steps: list[dict]) -> list[str]:
    for s in steps:
        if s.get("name") == "contracts" and isinstance(s.get("output"), dict):
            return list((s["output"].get("brief") or {}).get("done_when") or [])
    return []


def collect(corpus: Path = CORPUS) -> list[dict]:
    """One case per mission in the corpus that has a delivered answer and at least one evaluator verdict."""
    cases = []
    for f in sorted(corpus.glob("*/*.json.gz")):
        try:
            d = json.loads(gzip.open(f, "rt", encoding="utf-8").read())
        except (OSError, ValueError):
            continue
        mission = d.get("mission") or {}
        answer = mission.get("answer") if isinstance(mission.get("answer"), dict) else {}
        text = (answer.get("answer") or "").strip()
        steps = mission.get("steps") or []
        evals = _evaluator_steps(steps)
        if not text or not evals:
            continue
        last = sorted(evals, key=lambda s: s.get("idx", 0))[-1]["output"]
        verdict = last.get("verdict")
        if verdict not in ("met", "not_met", "impossible"):
            continue
        cases.append({"id": f"{d.get('run')}/{d.get('key')}", "goal": mission.get("goal") or "",
                      "done_when": _done_when(steps), "answer": text,
                      "judge": {"verdict": verdict, "reason": str(last.get("reason") or "")}})
    return cases


def select(cases: list[dict], per_class: int, seed: int, exclude: set[str] = frozenset()) -> list[dict]:
    """Every not_met case not yet labelled (there are few), and a seeded draw of up to per_class met cases, so that both
    outcomes are present in the labelling set. Cases in exclude already have labels and are skipped."""
    rng = random.Random(seed)
    pool_not = sorted([c for c in cases if c["judge"]["verdict"] == "not_met" and c["id"] not in exclude], key=lambda c: c["id"])
    pool_met = sorted([c for c in cases if c["judge"]["verdict"] == "met" and c["id"] not in exclude], key=lambda c: c["id"])
    return pool_not + rng.sample(pool_met, min(per_class, len(pool_met)))


def blind_name(case_id: str) -> str:
    return case_id.replace("/", "__") + ".md"


def write_blind(chosen: list[dict], out: Path) -> None:
    """Blind case files, named by case id: goal, completion criteria and the delivered answer only. The verdict is never here."""
    (out / "blind").mkdir(parents=True, exist_ok=True)
    for c in chosen:
        body = ["# Case " + c["id"], "", "## Goal", c["goal"], "", "## Completion criteria (done when)"]
        body += [f"- {x}" for x in c["done_when"]] or ["- (none recorded)"]
        body += ["", "## Delivered answer", c["answer"], ""]
        (out / "blind" / blind_name(c["id"])).write_text("\n".join(body), encoding="utf-8")


def build(per_class: int, seed: int, out: Path = OUT, labels: Path | None = None) -> dict:
    """Write the cases still to label (all not_met, plus a seeded met sample) and their blind files. Cases that already
    have a label in the labels file are skipped, so a rebuild never relabels or drops work."""
    cases = collect()
    done = set(json.loads(labels.read_text(encoding="utf-8"))["labels"]) if labels and labels.exists() else set()
    chosen = select(cases, per_class, seed, exclude=done)
    out.mkdir(parents=True, exist_ok=True)
    (out / "cases.json").write_text(json.dumps({"seed": seed, "cases": chosen}, indent=2, ensure_ascii=False), encoding="utf-8")
    if (out / "blind").exists():
        for f in (out / "blind").glob("*.md"):
            f.unlink()
    write_blind(chosen, out)
    return {"corpus_cases": len(cases), "already_labelled": len(done), "to_label": len(chosen),
            "by_verdict": {v: sum(1 for c in chosen if c["judge"]["verdict"] == v) for v in ("met", "not_met")}}


def score(labels_path: Path) -> dict:
    """Agreement of the lead evaluator's met / not_met with the labels. cannot_judge is counted, never scored as agreement.
    A labelled case the corpus no longer holds a lead verdict for is listed, not scored."""
    cases = {c["id"]: c for c in collect()}
    labels = json.loads(labels_path.read_text(encoding="utf-8"))["labels"]
    bad = sorted(k for k, v in labels.items() if v.get("label") not in LABELS)
    if bad:
        raise SystemExit(f"invalid labels: {bad}")
    gone = sorted(k for k in labels if k not in cases)
    labels = {k: v for k, v in labels.items() if k in cases}
    tally = {"agree": 0, "disagree": 0, "cannot_judge": 0}
    confusion: dict[str, int] = {}
    for cid, lab in labels.items():
        judged = cases[cid]["judge"]["verdict"]
        confusion[f"judge {judged} / label {lab['label']}"] = confusion.get(f"judge {judged} / label {lab['label']}", 0) + 1
        if lab["label"] == "cannot_judge":
            tally["cannot_judge"] += 1
        elif (judged == "met") == (lab["label"] == "met"):
            tally["agree"] += 1
        else:
            tally["disagree"] += 1
    scored = tally["agree"] + tally["disagree"]
    return {"scored": scored, **tally, "agreement": (tally["agree"] / scored) if scored else None, "confusion": confusion,
            "not_in_corpus_now": gone}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write cases and blind case files (no model call)")
    b.add_argument("--per-class", type=int, default=15)
    b.add_argument("--seed", type=int, default=17)
    b.add_argument("--labels", type=Path, default=ROOT / "docs" / "prophet" / "judge_calibration" / "labels.json")
    s = sub.add_parser("score", help="agreement of the evaluator with a labels file")
    s.add_argument("labels", type=Path)
    args = p.parse_args(argv[1:])
    if args.cmd == "build":
        print(json.dumps(build(args.per_class, args.seed, labels=args.labels), indent=2))
        return 0
    print(json.dumps(score(args.labels), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
