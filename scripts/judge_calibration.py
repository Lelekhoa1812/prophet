"""Calibrate the goal loop's model evaluator (the LLM judge) against labelled cases (judgement gap O1, 2026-12-17).

The evaluator decides whether a run's answer meets its goal (verdict met, not_met or impossible). Its own input is not stored,
so each case pairs what the stored run delivered with the evaluator's last verdict on that run:

  goal, done_when (the brief's completion criteria), the delivered answer  -> seen by labellers, blind to the verdict
  the evaluator's last verdict, its reason                                  -> held back until scoring

`build` writes the cases and blind case files. No model is called. Labels are written by a reviewer (an agent or the owner)
into a labels file, one label per case with a reason that cites the answer. `score` compares the evaluator with the labels.

`live` re-judges each labelled answer with a named model (the goal loop's first planner model, pinned) under the goal loop's
own evaluator prompt, with the answer-only route: the completion criteria and the written answer, no stored evidence. It is
a paid run, approved on 2026-12-18 for the goal loop's model at about 580,000 input tokens. It is capped at MAX_CALLS calls and
MAX_INPUT_TOKENS estimated input tokens, runs one call at a time, and skips any case already written, so it can be resumed.
`live-score` compares those verdicts with the labels, and with the evaluator's original verdicts.

    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py build --per-class 15
    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py score data/judge_calibration/labels.json
    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py live --dry-run
    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py live
    PYTHONPATH=src .venv/bin/python scripts/judge_calibration.py live-score
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import sys
import time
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


# The judge for the live run: the goal loop's first planner model, pinned so each record names the model it came from.
LIVE_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
LIVE_DIR = OUT / "live"
LIVE_LABELS = ROOT / "docs" / "prophet" / "judge_calibration" / "labels.json"
MAX_CALLS = 62                  # one call per labelled case; the approved run covered 62
MAX_INPUT_TOKENS = 700_000      # a guard on the estimate; the approved budget was about 580,000 input tokens
CHARS_PER_TOKEN = 3.5           # a rough estimate from characters, stated so the guard is visible


def _live_file(out: Path, case_id: str) -> Path:
    return out / (blind_name(case_id)[:-3] + ".json")


def live_messages(case: dict) -> list[dict]:
    """The goal loop's evaluator messages on the answer-only route: the completion criteria and the written answer, with
    no stored evidence. The labellers saw the same three things."""
    from prophet_agent.runtime import goal
    criteria = "\n".join(f"- {x}" for x in case["done_when"]) or "- (none recorded)"
    context = f"Completion criteria (done when):\n{criteria}\n\nWritten answer to judge:\n{case['answer']}"
    return goal._eval_messages(case["goal"], [], goal.Memo(), context, False)


def live_plan(labels_path: Path) -> dict:
    """What the live run would send: the labelled cases that are in the corpus, the calls and the estimated input tokens."""
    labels = json.loads(labels_path.read_text(encoding="utf-8"))["labels"]
    cases = {c["id"]: c for c in collect()}
    ids = sorted(k for k in labels if k in cases)
    messages = {i: live_messages(cases[i]) for i in ids}
    chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages.values())
    return {"ids": ids, "cases": cases, "messages": messages, "model": LIVE_MODEL, "calls": len(ids),
            "estimated_input_tokens": int(chars / CHARS_PER_TOKEN)}


EVIDENCE_ALL_CASES = 60              # approved 2026-12-19: every labelled case on the evidence route
EVIDENCE_ALL_TOKEN_CAP = 4_000_000   # the approved budget: about 3.8 million estimated input tokens


def evidence_all_plan(labels_path: Path) -> dict:
    """Every labelled case in the corpus, on the evidence route. Records already on file (the 10-case sample) are skipped
    by the run, so only the rest is sent."""
    labels = json.loads(labels_path.read_text(encoding="utf-8"))["labels"]
    cases = {c["id"]: c for c in collect()}
    ids = sorted(k for k in labels if k in cases)
    messages = {i: evidence_messages(cases[i], _steps_for(i)) for i in ids}
    chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages.values())
    return {"ids": ids, "cases": cases, "messages": messages, "model": LIVE_MODEL, "calls": len(ids),
            "estimated_input_tokens": int(chars / CHARS_PER_TOKEN)}


def run_live(labels_path: Path = LIVE_LABELS, out: Path | None = None, dry_run: bool = False,
             route: str = "answer") -> dict:
    """Re-judge labelled cases with LIVE_MODEL. One call at a time. A case with a verdict on file is skipped; a case
    that errored is tried again, so a resumed run fills the gaps. Errors are recorded by type, never by text from the call.
    route "answer": all labelled cases, criteria and answer only (the first route, stopped: no evidence, see the module doc).
    route "evidence": a balanced sample of EVIDENCE_CASES with the stored tool history before the last verdict."""
    if route == "evidence":
        plan = evidence_plan(labels_path)
        out = out or EVIDENCE_LIVE_DIR
        cap_calls, cap_tokens = EVIDENCE_CASES, EVIDENCE_TOKEN_CAP
    elif route == "evidence_all":
        plan = evidence_all_plan(labels_path)
        out = out or EVIDENCE_LIVE_DIR
        cap_calls, cap_tokens = EVIDENCE_ALL_CASES, EVIDENCE_ALL_TOKEN_CAP
    else:
        plan = live_plan(labels_path)
        out = out or LIVE_DIR
        cap_calls, cap_tokens = MAX_CALLS, MAX_INPUT_TOKENS
    summary = {"route": route, **{k: plan[k] for k in ("model", "calls", "estimated_input_tokens")}}
    if plan["calls"] > cap_calls or plan["estimated_input_tokens"] > cap_tokens:
        raise SystemExit(f"over the approved cap: {summary}")
    if dry_run:
        return {**summary, "dry_run": True, "ids": plan["ids"]}
    from prophet_agent.nim.transport import shared_client
    from prophet_agent.runtime import goal
    brain = goal.NimBrain(shared_client("nim"), models=[LIVE_MODEL], max_tokens=4096)
    out.mkdir(parents=True, exist_ok=True)
    sent = failed = 0
    for cid in plan["ids"]:
        f = _live_file(out, cid)
        if f.exists() and "verdict" in json.loads(f.read_text(encoding="utf-8")):
            continue
        t0 = time.time()
        try:
            v = brain.decide(plan["messages"][cid], goal.EVAL_SCHEMA, "eval")
            rec = {"id": cid, "verdict": v.get("verdict"), "reason": str(v.get("reason") or "")[:400]}
            sent += 1
        except Exception as exc:          # recorded and counted; the run carries on with the next case
            rec = {"id": cid, "error": type(exc).__name__}
            failed += 1
        rec.update({"model": LIVE_MODEL, "seconds": round(time.time() - t0, 1)})
        f.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**summary, "sent": sent, "failed": failed}


EVIDENCE_LIVE_DIR = OUT / "live_evidence"
EVIDENCE_CASES = 10              # approved 2026-12-18: the evidence route on 10 labelled cases
EVIDENCE_TOKEN_CAP = 2_000_000   # the approved budget: about 1.9 million estimated input tokens for the 10 cases
EVIDENCE_SEED = 99


def _steps_for(case_id: str) -> list[dict]:
    run, key = case_id.split("/", 1)
    entry = json.loads(gzip.open(CORPUS / run / f"{key}.json.gz", "rt", encoding="utf-8").read())
    return entry["mission"]["steps"]


def history_before_verdict(steps: list[dict]) -> list[dict]:
    """The evaluator's input history: the tool items recorded before its last lead verdict. The verdict is cut off, and so
    is every evaluator step, so the judge cannot read its own earlier verdict or the step it is asked to judge."""
    evals = _evaluator_steps(steps)
    if not evals:
        return []
    cut = max(int(s.get("idx", 0)) for s in evals)
    return [s["output"] for s in steps
            if int(s.get("idx", 0)) < cut and not LEAD_EVAL.match(str(s.get("name", ""))) and isinstance(s.get("output"), dict)]


def evidence_messages(case: dict, steps: list[dict]) -> list[dict]:
    """The goal loop's evaluator messages with the stored history and the written answer, the route the loop itself uses
    when it judges a drafted answer."""
    from prophet_agent.runtime import goal
    criteria = "\n".join(f"- {x}" for x in case["done_when"]) or "- (none recorded)"
    context = f"Completion criteria (done when):\n{criteria}\n\nWritten answer to judge:\n{case['answer']}"
    return goal._eval_messages(case["goal"], history_before_verdict(steps), goal.Memo(), context, False)


def evidence_sample(labels: dict, cases: dict) -> list[str]:
    """A seeded, balanced sample: half labelled met, half not_met, filled from the rest when one label runs short."""
    rng = random.Random(EVIDENCE_SEED)
    picked: list[str] = []
    for lab in ("met", "not_met"):
        pool = sorted(k for k, v in labels.items() if k in cases and v["label"] == lab)
        picked += rng.sample(pool, min(EVIDENCE_CASES // 2, len(pool)))
    rest = sorted(k for k in labels if k in cases and k not in picked)
    while len(picked) < EVIDENCE_CASES and rest:
        picked.append(rest.pop(rng.randrange(len(rest))))
    return sorted(picked)


def evidence_plan(labels_path: Path) -> dict:
    labels = json.loads(labels_path.read_text(encoding="utf-8"))["labels"]
    cases = {c["id"]: c for c in collect()}
    ids = evidence_sample(labels, cases)
    messages = {i: evidence_messages(cases[i], _steps_for(i)) for i in ids}
    chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages.values())
    return {"ids": ids, "cases": cases, "messages": messages, "model": LIVE_MODEL, "calls": len(ids),
            "estimated_input_tokens": int(chars / CHARS_PER_TOKEN)}


def live_score(labels_path: Path = LIVE_LABELS, out: Path = LIVE_DIR, ids: list[str] | None = None) -> dict:
    """The live verdicts against the labels, and against the evaluator's original verdicts. met is agreement with a met
    label; not_met and impossible both count as not met. cannot_judge is counted, never scored as agreement. With ids, only
    those labelled cases are counted."""
    labels = json.loads(labels_path.read_text(encoding="utf-8"))["labels"]
    cases = {c["id"]: c for c in collect()}
    tally = {"agree": 0, "disagree": 0, "cannot_judge": 0, "errors": 0, "not_run": 0}
    confusion: dict[str, int] = {}
    vs_original = {"same": 0, "different": 0}
    verdicts: dict[str, int] = {}
    for cid in sorted(ids if ids is not None else labels):
        lab = labels[cid]
        if cid not in cases:
            continue
        f = _live_file(out, cid)
        if not f.exists():
            tally["not_run"] += 1
            continue
        rec = json.loads(f.read_text(encoding="utf-8"))
        if "verdict" not in rec:
            tally["errors"] += 1
            continue
        live = rec["verdict"]
        verdicts[live] = verdicts.get(live, 0) + 1
        key = f"live {live} / label {lab['label']}"
        confusion[key] = confusion.get(key, 0) + 1
        if lab["label"] == "cannot_judge":
            tally["cannot_judge"] += 1
        elif (live == "met") == (lab["label"] == "met"):
            tally["agree"] += 1
        else:
            tally["disagree"] += 1
        vs_original["same" if live == cases[cid]["judge"]["verdict"] else "different"] += 1
    scored = tally["agree"] + tally["disagree"]
    return {"scored": scored, **tally, "agreement": (tally["agree"] / scored) if scored else None,
            "live_verdicts": verdicts, "confusion": confusion, "live_vs_original_evaluator": vs_original,
            "model": LIVE_MODEL}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write cases and blind case files (no model call)")
    b.add_argument("--per-class", type=int, default=15)
    b.add_argument("--seed", type=int, default=17)
    b.add_argument("--labels", type=Path, default=ROOT / "docs" / "prophet" / "judge_calibration" / "labels.json")
    s = sub.add_parser("score", help="agreement of the evaluator with a labels file")
    s.add_argument("labels", type=Path)
    lv = sub.add_parser("live", help="PAID: re-judge labelled cases with the pinned model (--dry-run sends nothing)")
    lv.add_argument("--dry-run", action="store_true")
    lv.add_argument("--route", choices=("answer", "evidence", "evidence_all"), default="answer")
    ls = sub.add_parser("live-score", help="agreement of the live verdicts with the labels")
    ls.add_argument("--route", choices=("answer", "evidence", "evidence_all"), default="answer")
    args = p.parse_args(argv[1:])
    if args.cmd == "build":
        print(json.dumps(build(args.per_class, args.seed, labels=args.labels), indent=2))
        return 0
    if args.cmd == "live":
        print(json.dumps(run_live(dry_run=args.dry_run, route=args.route), indent=2))
        return 0
    if args.cmd == "live-score":
        if args.route == "evidence":
            ids = evidence_sample(json.loads(LIVE_LABELS.read_text(encoding="utf-8"))["labels"],
                                  {c["id"]: c for c in collect()})
            print(json.dumps(live_score(out=EVIDENCE_LIVE_DIR, ids=ids), indent=2))
        elif args.route == "evidence_all":
            labels = json.loads(LIVE_LABELS.read_text(encoding="utf-8"))["labels"]
            cases = {c["id"] for c in collect()}
            ids = sorted(k for k in labels if k in cases)
            print(json.dumps(live_score(out=EVIDENCE_LIVE_DIR, ids=ids), indent=2))
        else:
            print(json.dumps(live_score(), indent=2))
        return 0
    print(json.dumps(score(args.labels), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
