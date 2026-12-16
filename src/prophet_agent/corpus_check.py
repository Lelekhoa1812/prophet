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
the text the model wrote (the answer up to the first block code appended) and the stored evidence plus the pages the mission
read, with the mission's sandbox files written to a temporary folder so the file-backed checks read what the mission wrote.
The blocks code appends after the checks (market prices, driver scan, accuracy check and others) get the market-range and
figure checks, because a block that disagrees with the sources the checks read is a code defect the person would see, and the
gate is where a code defect is caught (round 20261212-174739 SPX: the market block's bracket range failed the range check).
The blocking check names, the unsupported figures and the failing code-written blocks are the verdict. The expectations file
(tests/prophet_agent/corpus_expectations.json) holds the reviewed verdict per mission; a difference fails the gate and is
printed per check as newly blocking or no longer blocking, so the reviewer decides which is a fix and which a regression and
records the decision by re-running with --update in the same change. Missions not in the expectations file are reported, not
checked against anything: new rounds join by a reviewed --add-new. With no corpus on this machine the check is skipped.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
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
WAIVERS = ROOT / "tests" / "prophet_agent" / "corpus_waivers.json"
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


def code_blocks(text: str) -> tuple[str, list[tuple[str, str]]]:
    """The answer split into the text the model wrote and the blocks code appended after the checks ran, as (name, text) in
    order. Each block opens with its own fixed header, and the goal loop appends them only at the end of the answer."""
    from .runtime import driver_quality, league_table, market_block, monthly_path, scan_table
    openings = {"horizon": "Horizon check (computed)", "season": league_table.HEADER, "months": monthly_path.HEADER,
                "scan": scan_table.HEADER, "market": market_block.HEADER, "view": driver_quality.HEADER,
                "trust": "**Accuracy check (computed from the stored backtest):**"}
    hits = sorted((text.find(h), name) for name, h in openings.items() if text.find(h) >= 0)
    if not hits:
        return text, []
    blocks = [(name, text[pos:hits[n + 1][0] if n + 1 < len(hits) else len(text)]) for n, (pos, name) in enumerate(hits)]
    return text[:hits[0][0]], blocks


def web_evidence(mission: dict, entry: dict | None = None) -> list[dict]:
    """The passages of every page the mission read, as the goal loop adds them for its figure check (goal._web_evidence):
    the tool ledger's passages kept with the entry (schema 2), or for an older entry rebuilt from the stored act steps, which
    hold less (the planner's clipped view)."""
    if isinstance(entry, dict) and isinstance(entry.get("web_passages"), list):
        from .runtime.goal import web_sources_item
        return web_sources_item([str(t) for t in entry["web_passages"]])
    texts: list[str] = []
    for step in mission.get("steps") or []:
        out = step.get("output")
        if not (str(step.get("name", "")).startswith("act") and isinstance(out, dict)
                and out.get("tool") in ("web_research", "web_fetch") and isinstance(out.get("result"), dict)):
            continue
        res = out["result"]
        for src in res.get("sources") or []:
            if isinstance(src, dict):
                texts.extend(str(p.get("text", "")) for p in src.get("passages") or [] if isinstance(p, dict))
        if isinstance(res.get("text"), str):
            texts.append(res["text"])
    return [{"kind": "tool", "tool": "web_sources", "args": {}, "result": {"passages": texts}}] if texts else []


# Blocks whose figures the figure check reads. The driver view block quotes stored driver_map entries verbatim (each checked
# against its cited evidence when the call was made), and a sub-agent's own arithmetic in a magnitude ("~$635 billion over 71
# days", round 20261212-174739 GOLD) is in no tool result, so the figure check cannot judge it there.
GROUNDED_BLOCKS = ("horizon", "season", "months", "scan", "market", "trust")


@contextlib.contextmanager
def _sandbox_at(root: Path):
    """Point the checks that read the sandbox without being given a folder (the figure check's saved scan dates, read from
    sandbox.runner.SANDBOX_ROOT; goal's own SANDBOX_ROOT) at the kept mission's restored files for one verdict. Gate of
    2026-12-12: GOLD 20261212-192749 lost three scan break dates once the panel loop removed the round's live sandbox folder.
    Each worker checks one mission at a time, so the swap is not shared."""
    from .runtime import goal as goal_mod
    from .sandbox import runner
    saved = (runner.SANDBOX_ROOT, goal_mod.SANDBOX_ROOT)
    runner.SANDBOX_ROOT = goal_mod.SANDBOX_ROOT = root
    try:
        yield root
    finally:
        runner.SANDBOX_ROOT, goal_mod.SANDBOX_ROOT = saved


class _Timeout(Exception):
    pass


def _alarm(*_):
    raise _Timeout()


# Checks that read a file from the sandbox run folder. Their failure on a replay with no snapshot says nothing about the answer.
# Measured 2026-12-16 over the corpus: the live run never failed deliverable_exists or analysis_ledger (0 of 445 missions),
# and every replay block of either (71 + 71) sat on a mission with sandbox_missing set.
SNAPSHOT_GAP_CHECKS = frozenset({"deliverable_exists", "analysis_ledger"})


def split_snapshot_gap(found: list[dict], entry: dict) -> tuple[list[dict], list[str]]:
    """Blocking results with the checks a missing sandbox snapshot cannot decide moved aside as unverifiable.

    A mission archived without its sandbox files has no run folder to rebuild, so its report check reads the folder as empty.
    Those results say nothing about the answer, so they are not blocks. Every other check still blocks."""
    if not entry.get("sandbox_missing"):
        return list(found), []
    unverifiable = sorted({str(c.get("name")) for c in found if c.get("name") in SNAPSHOT_GAP_CHECKS})
    return [c for c in found if c.get("name") not in SNAPSHOT_GAP_CHECKS], unverifiable


def verdict(entry: dict, timeout_s: int = MISSION_TIMEOUT_S) -> dict:
    """The blocking checks and unsupported figures for one kept mission, as the goal loop would see them today."""
    from .runtime import contracts, grounding, prediction_quality
    from .runtime import goal as goal_mod

    mission = entry.get("mission") or {}
    answer = mission.get("answer") if isinstance(mission.get("answer"), dict) else {}
    text = str(answer.get("answer") or "")
    if not text.strip():
        return {"stored": answer.get("status"), "skipped": "no answer text"}
    evidence = answer.get("evidence") or []
    pages = web_evidence(mission, entry)
    goal = str(mission.get("goal") or "")
    model_text, blocks = code_blocks(text)
    today = _today(mission)
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(timeout_s)
    try:
        with tempfile.TemporaryDirectory(prefix="corpus-") as tmp, _sandbox_at(Path(tmp)):
            run_root = panel_corpus.materialise(entry, Path(tmp))
            # The model's text gets every check, as the goal loop ran them before it appended its own blocks.
            predictions = prediction_quality.prediction_checks(evidence, goal, model_text)
            crashed = sorted({str(c.get("check")) for c in predictions if c.get("name") == "check_error"})
            on_text = (contracts.blocking(contracts.check_answer(model_text, evidence, run_root=run_root, goal=goal))
                       + contracts.blocking(predictions))
            if on_text and blocks:
                # A requirement the person reads met in a code-written block is met (round 20261212-202316 AURATE: the
                # market's own forecast is stated in the market block, so market_stated failed on the model's text alone).
                # A check blocks only when it fails on the delivered text too.
                delivered_text = (contracts.blocking(contracts.check_answer(text, evidence, run_root=run_root, goal=goal))
                                  + contracts.blocking(prediction_quality.prediction_checks(evidence, goal, text)))
                still = {c.get("name") for c in delivered_text}
                on_text = [c for c in on_text if c.get("name") in still]
            found = (on_text
                     + contracts.blocking(goal_mod.horizon_checks(goal, evidence, today))
                     + contracts.blocking(contracts.check_evidence(evidence, run_root=run_root)))
            # A mission whose sandbox snapshot was not kept cannot have its run folder rebuilt, so its report reads as
            # missing. Live, the folder exists and the check passed: none of these missions' stored answers list it as a
            # failure. Recorded as unverifiable, not as a block (71 of 71 recorded deliverable_exists blocks, 2026-12-16).
            found, unverifiable = split_snapshot_gap(found, entry)
            unsupported = grounding.unverified(model_text, evidence + pages, goal, today)
            # The code-written blocks must agree with the sources the checks read: a disagreement is a code defect.
            delivered: set[str] = set()
            for name, block in blocks:
                if prediction_quality.check_market_ranges(block, evidence):
                    delivered.add(f"{name}: answer_market_range_matches_benchmark")
                if name in GROUNDED_BLOCKS:
                    delivered.update(f"{name}: unsupported {fig}" for fig in grounding.unverified(block, evidence, goal, today))
    except _Timeout:
        return {"stored": answer.get("status"), "error": f"timeout after {timeout_s} s"}
    except Exception as exc:  # noqa: BLE001 - a crashed check is a verdict of its own, compared like any other
        return {"stored": answer.get("status"), "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    finally:
        signal.alarm(0)
    return {"stored": answer.get("status"), "blocking": sorted({str(c.get("name")) for c in found}),
            "unsupported": sorted({str(u) for u in unsupported}), "delivered": sorted(delivered),
            **({"check_errors": crashed} if crashed else {}),
            **({"unverifiable": unverifiable} if unverifiable else {})}


def _verdict_of(path: str) -> tuple[str, dict]:
    p = Path(path)
    return f"{p.parent.name}/{p.name[:-len('.json.gz')]}", verdict(panel_corpus.load(p))


def run(paths: list[Path], workers: int) -> dict[str, dict]:
    """Verdicts for the given corpus files. A mission that timed out in the parallel pass is checked again alone with four
    times the limit (gate of 2026-12-12: GOLD 20261205-150339 timed out while a panel round and a replay shared the machine),
    so the load on the machine does not change a verdict."""
    if workers <= 1:
        out = dict(_verdict_of(str(p)) for p in paths)
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            out = dict(pool.map(_verdict_of, [str(p) for p in paths], chunksize=1))
    for path in paths:
        mid = f"{path.parent.name}/{path.name[:-len('.json.gz')]}"
        if str((out.get(mid) or {}).get("error") or "").startswith("timeout"):
            out[mid] = verdict(panel_corpus.load(path), MISSION_TIMEOUT_S * 4)
    return out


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
        eb, ea = set(was.get("check_errors") or []), set(now.get("check_errors") or [])
        lines += [f"{mid}: {name} now raises" for name in sorted(ea - eb)]
        lines += [f"{mid}: {name} no longer raises" for name in sorted(eb - ea)]
        db, da = set(was.get("delivered") or []), set(now.get("delivered") or [])
        lines += [f"{mid}: code-written {item} now fails" for item in sorted(da - db)]
        lines += [f"{mid}: code-written {item} no longer fails" for item in sorted(db - da)]
    return lines


def load_waivers(path: Path = WAIVERS) -> dict:
    if not path.is_file():
        return {"waivers": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_waivers(data: dict, path: Path = WAIVERS) -> None:
    body = {"waivers": {m: data["waivers"][m] for m in sorted(data["waivers"])}}
    path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def unwaived_blocks(actual: dict[str, dict], waivers: dict) -> list[str]:
    """A blocking check fails the gate unless the owner (or a seed, labelled as such) waived it for that mission.
    A waiver never expires. Owner decision, 2026-12-15: owner only, no lasting limit. See ARCHITECTURE_REVIEW_20261215 3.2."""
    recorded = waivers.get("waivers") or {}
    lines = []
    for mid in sorted(actual):
        waived = recorded.get(mid) or {}
        for name in sorted(actual[mid].get("blocking") or []):
            if name not in waived:
                lines.append(f"{mid}: {name} blocks and has no waiver")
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
    parser.add_argument("--waive", nargs=2, metavar=("MISSION", "CHECK"),
                        help="waive a blocking check for one mission, e.g. --waive 20261215-052619/AURATE answer_latest_value")
    parser.add_argument("--reason", default="", help="why the check is waived (required with --waive)")
    args = parser.parse_args(argv[1:])
    if args.waive:
        mission, check = args.waive
        if not args.reason.strip():
            print("corpus check: --waive needs --reason", file=sys.stderr)
            return 2
        data = load_waivers()
        data["waivers"].setdefault(mission, {})[check] = {"reason": args.reason.strip(), "by": "owner",
                                                          "date": datetime.date.today().isoformat()}
        save_waivers(data)
        print(f"corpus check: waived {check} for {mission}")
        return 0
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
    changed = compare(known, actual) + unwaived_blocks(actual, load_waivers())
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
