"""Re-run today's answer checks over every kept panel mission and compare them with a reviewed expectations file.

    PYTHONPATH=src .venv/bin/python -m prophet_agent.corpus_check              # compare; exit 1 when a verdict changed
    PYTHONPATH=src .venv/bin/python -m prophet_agent.corpus_check --update     # write today's verdicts as the expectations
    PYTHONPATH=src .venv/bin/python -m prophet_agent.corpus_check --add-new    # add kept missions not yet reviewed

Motivation vs Logic
Motivation: each round's repair was tested against one hand-written sentence, so a repair that fixed one answer could block
others or stop catching a real defect, and nothing showed it until a panel round an hour later. The architecture review of
2026-12-12 re-ran the checks over 101 stored answers and found 18 verdicts on 5-6 December answers that had changed under
checks that already existed, with no way to tell a fixed miss from a new false positive. The owner chose the corpus first.
Logic: for each mission in the panel corpus (prophet_agent.panel_corpus) this runs the answer checks the goal loop runs before
delivery: check_answer, prediction_checks, horizon_checks, check_evidence and the figure check (grounding.unverified), over
the stored answer text and evidence, with the mission's sandbox files written to a temporary folder so the file-backed checks
read what the mission wrote. The blocking check names and the unsupported figures are the verdict. The expectations file
(tests/prophet_agent/corpus_expectations.json) holds the reviewed verdict per mission; a difference fails the gate and is
printed per check as newly blocking or no longer blocking, so the reviewer decides which is a fix and which a regression and
records the decision by re-running with --update in the same change. Missions not in the expectations file are reported, not
checked against anything: new rounds join by a reviewed --add-new. With no corpus on this machine the check is skipped.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import panel_corpus
from .config import ROOT

EXPECTATIONS = ROOT / "tests" / "prophet_agent" / "corpus_expectations.json"
CHECK_MODULES = ("contracts.py", "prediction_quality.py", "grounding.py", "goal.py", "driver_quality.py", "market_block.py")
MISSION_TIMEOUT_S = 180


def check_set_version() -> str:
    """A short hash of the check modules' source, so the expectations file says which checks produced it."""
    h = hashlib.sha256()
    for name in CHECK_MODULES:
        path = ROOT / "src" / "prophet_agent" / "runtime" / name
        if path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()[:12]


def _today(mission: dict) -> str | None:
    for step in mission.get("steps") or []:
        if step.get("name") == "contracts":
            today = ((step.get("output") or {}).get("v") or {}).get("today")
            if today:
                return str(today)
    created = mission.get("created")
    if isinstance(created, (int, float)) and created > 0:
        return time.strftime("%Y-%m-%d", time.localtime(created))
    return None


class _Timeout(Exception):
    pass


def _alarm(*_):
    raise _Timeout()


def verdict(entry: dict) -> dict:
    """The blocking checks and unsupported figures for one kept mission, as the goal loop would see them today."""
    from .runtime import contracts, grounding, prediction_quality
    from .runtime import goal as goal_mod

    mission = entry.get("mission") or {}
    answer = mission.get("answer") if isinstance(mission.get("answer"), dict) else {}
    text = str(answer.get("answer") or "")
    if not text.strip():
        return {"stored": answer.get("status"), "skipped": "no answer text"}
    evidence = answer.get("evidence") or []
    goal = str(mission.get("goal") or "")
    today = _today(mission)
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(MISSION_TIMEOUT_S)
    try:
        with tempfile.TemporaryDirectory(prefix="corpus-") as tmp:
            run_root = panel_corpus.materialise(entry, Path(tmp))
            found = (contracts.blocking(contracts.check_answer(text, evidence, run_root=run_root, goal=goal))
                     + contracts.blocking(prediction_quality.prediction_checks(evidence, goal, text))
                     + contracts.blocking(goal_mod.horizon_checks(goal, evidence, today))
                     + contracts.blocking(contracts.check_evidence(evidence, run_root=run_root)))
            unsupported = grounding.unverified(text, evidence, goal, today)
    except _Timeout:
        return {"stored": answer.get("status"), "error": f"timeout after {MISSION_TIMEOUT_S} s"}
    except Exception as exc:  # noqa: BLE001 - a crashed check is a verdict of its own, compared like any other
        return {"stored": answer.get("status"), "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    finally:
        signal.alarm(0)
    return {"stored": answer.get("status"), "blocking": sorted({str(c.get("name")) for c in found}),
            "unsupported": sorted({str(u) for u in unsupported})}


def _verdict_of(path: str) -> tuple[str, dict]:
    p = Path(path)
    return f"{p.parent.name}/{p.name[:-len('.json.gz')]}", verdict(panel_corpus.load(p))


def run(paths: list[Path], workers: int) -> dict[str, dict]:
    if workers <= 1:
        return dict(_verdict_of(str(p)) for p in paths)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(_verdict_of, [str(p) for p in paths], chunksize=1))


def compare(expected: dict[str, dict], actual: dict[str, dict]) -> list[str]:
    """One line per changed verdict, grouped by check: newly blocking, no longer blocking, figures, errors."""
    lines: list[str] = []
    for mid in sorted(set(expected) & set(actual)):
        was, now = expected[mid], actual[mid]
        for key in ("skipped", "error"):
            if was.get(key) != now.get(key):
                lines.append(f"{mid}: {key} was {was.get(key)!r}, now {now.get(key)!r}")
        before, after = set(was.get("blocking") or []), set(now.get("blocking") or [])
        lines += [f"{mid}: {name} now blocks" for name in sorted(after - before)]
        lines += [f"{mid}: {name} no longer blocks" for name in sorted(before - after)]
        fb, fa = set(was.get("unsupported") or []), set(now.get("unsupported") or [])
        if fb != fa:
            lines.append(f"{mid}: unsupported figures +{sorted(fa - fb)[:8]} -{sorted(fb - fa)[:8]}")
    return lines


def load_expectations(path: Path = EXPECTATIONS) -> dict:
    if not path.is_file():
        return {"check_set": None, "missions": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def write_expectations(missions: dict[str, dict], path: Path = EXPECTATIONS) -> None:
    body = {"check_set": check_set_version(), "missions": {k: missions[k] for k in sorted(missions)}}
    path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Re-run the answer checks over the panel corpus.")
    parser.add_argument("--update", action="store_true", help="write today's verdicts for every kept mission")
    parser.add_argument("--add-new", action="store_true", help="add kept missions not in the expectations file")
    parser.add_argument("--workers", type=int, default=max(1, min(8, (os.cpu_count() or 2) - 2)))
    args = parser.parse_args(argv[1:])
    paths = panel_corpus.entries()
    if not paths:
        print("corpus check: no panel corpus on this machine (data/panel_corpus); skipped")
        return 0
    exp = load_expectations()
    known = exp.get("missions") or {}
    ids = {f"{p.parent.name}/{p.name[:-len('.json.gz')]}": p for p in paths}
    if args.update:
        targets = list(ids.values())
    elif args.add_new:
        targets = [p for mid, p in ids.items() if mid not in known]
    else:
        targets = [p for mid, p in ids.items() if mid in known]
    started = time.time()
    actual = run(targets, args.workers)
    took = round(time.time() - started)
    if args.update or args.add_new:
        write_expectations({**({} if args.update else known), **actual})
        print(f"corpus check: wrote {len(actual)} verdicts to {EXPECTATIONS.relative_to(ROOT)} in {took} s")
        return 0
    changed = compare(known, actual)
    unreviewed = sorted(set(ids) - set(known))
    missing = sorted(set(known) - set(ids))
    print(f"corpus check: {len(actual)} missions re-checked in {took} s with check set {check_set_version()} "
          f"(expectations from {exp.get('check_set')}); {len(unreviewed)} kept but not reviewed; "
          f"{len(missing)} expected but not kept here")
    for line in changed:
        print("  " + line)
    if changed:
        print("corpus check: FAIL. Review each change; when it is intended, run with --update and commit the file.")
        return 1
    print("corpus check: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
