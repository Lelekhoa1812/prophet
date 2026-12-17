"""Corpus repeat tier (architecture review 3.1): run a fixed sample of panel missions several times and measure the spread.

Each repeat is one research-panel round of the same keys, written to its own folder and kept in a separate corpus
(data/variance/corpus), so the real panel corpus and the panel loop's round records are not touched. Each repeat's
blocking checks are computed with the corpus check's own verdict; the summary says, per mission, whether the blocking
checks and the stored status held across the repeats.

Headline figures are not measured here: that needs a figure-extraction step this tier does not have yet.

    PYTHONPATH=src .venv/bin/python scripts/variance_repeats.py                 # dry run: the plan, no model call
    PYTHONPATH=src .venv/bin/python scripts/variance_repeats.py --live          # spends model calls: 3 full rounds
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "workflows"))

from prophet_agent import corpus_check, panel_corpus  # noqa: E402
from prophet_agent.variance_gate import pass_hat_k  # noqa: E402
from research_panel import PANEL, SKIPPED_BY_DEFAULT  # noqa: E402

PYTHON = ROOT / ".venv" / "bin" / "python"
VAR_ROOT = ROOT / "data" / "variance"
# The four active panel missions. VNUNEMP and AUUNEMP are excluded by owner instruction (2026-12-03), so the sample is 4, not 5.
DEFAULT_KEYS = ["EPL", "GOLD", "SPX", "AURATE"]


def plan(keys: list[str], repeats: int) -> dict:
    return {"keys": keys, "repeats": repeats, "rounds": repeats, "missions": len(keys) * repeats,
            "note": "each planner decision is one model call; a full mission has about 300 planner decisions, so the "
                    "run is thousands of calls. The panel loop is running and shares the API server."}


def api_ready(url: str = "http://127.0.0.1:8010/api/health", wait_s: int = 120) -> bool:
    """The panel's missions talk to the live API. A round started while the API is still booting fails at once with
    'connection refused' for every mission (run 20261217-231140), so a round waits for the API to answer first."""
    import time
    import urllib.request
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(3)
    return False


def run_round(keys: list[str], out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    if not api_ready():
        raise SystemExit("the live API did not answer /api/health within 120 seconds; no repeat was run")
    log = out / "round.log"
    with log.open("w", encoding="utf-8") as logf:
        subprocess.run([str(PYTHON), str(ROOT / "scripts" / "workflows" / "research_panel.py"), "--parallel", str(len(keys)),
                        "--out-root", str(out), "--no-keep", *keys], cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT, check=False)
    return out


def verdicts(run_dir: Path, corpus: Path) -> dict[str, dict]:
    """Keep the repeat into its own corpus, then compute each mission's verdict with the corpus check."""
    sha = None
    kept = panel_corpus.archive_round(run_dir, sha, dest=corpus)
    out = {}
    for path in kept:
        entry = panel_corpus.load(path)
        key = path.name[:-len('.json.gz')]
        out[key] = corpus_check.verdict(entry)
    return out


def summarise(repeats: list[dict[str, dict]], keys: list[str], k: int | None = None) -> dict:
    k = len(repeats) if k is None else k
    per_key = {}
    for key in keys:
        rows = [r.get(key) for r in repeats]
        blocking = [tuple(sorted(v.get("blocking") or [])) if v and not v.get("error") and not v.get("skipped") else None
                    for v in rows]
        status = [v.get("stored") if v else None for v in rows]
        seen = [b for b in blocking if b is not None]
        per_key[key] = {
            "repeats_with_verdict": len(seen),
            "stored_status": status,
            "blocking_per_repeat": [list(b) if b is not None else None for b in blocking],
            "blocking_stable": len(set(seen)) <= 1 and len(seen) == len(rows),
            "blocking_union": sorted({n for b in seen for n in b}),
            "blocking_pass_rate": (sum(1 for b in seen if not b) / len(seen)) if seen else None,
            "pass_hat_k": pass_hat_k(sum(1 for b in seen if not b), len(seen), k),
            "errors": [v.get("error") or v.get("skipped") for v in rows if v and (v.get("error") or v.get("skipped"))],
        }
    return {"keys": keys, "k": k, "per_key": per_key}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("keys", nargs="*", default=DEFAULT_KEYS, help=f"mission keys (default {' '.join(DEFAULT_KEYS)})")
    parser.add_argument("--repeats", type=int, default=3)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan only (default)")
    mode.add_argument("--live", action="store_true", help="run the rounds and write the summary")
    mode.add_argument("--compare", type=Path, metavar="SUMMARY",
                      help="gate on spread: compare a summary.json with the committed baseline (no model call); exit 1 on failure")
    args = parser.parse_args(argv[1:])
    if args.compare:
        from prophet_agent import variance_gate
        failures = variance_gate.compare(variance_gate.load_baseline(), json.loads(args.compare.read_text(encoding="utf-8")))
        for line in failures:
            print(f"variance gate: {line}")
        print("variance gate: " + ("FAIL" if failures else "PASS"))
        return 1 if failures else 0
    unknown = [k for k in args.keys if k not in PANEL or k in SKIPPED_BY_DEFAULT]
    if unknown:
        parser.error(f"not panel keys: {', '.join(unknown)}")
    if not args.live:
        print(json.dumps(plan(args.keys, args.repeats), indent=2))
        print("dry run: no round was started. Pass --live to run it.")
        return 0
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_root = VAR_ROOT / stamp
    corpus = VAR_ROOT / "corpus"
    repeats = []
    for i in range(1, args.repeats + 1):
        rd = run_round(args.keys, run_root / f"r{i}")
        repeats.append(verdicts(rd, corpus))
        print(f"repeat {i}: {len(repeats[-1])} verdicts", flush=True)
    summary = summarise(repeats, args.keys)
    summary.update({"run": stamp, "repeats": args.repeats, "check_set": corpus_check.check_set_version()})
    (run_root / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    empty = [i + 1 for i, r in enumerate(repeats) if not r]
    if empty:
        # A round with no verdicts measured nothing. Exit non-zero so an unattended run cannot pass for a result.
        print(f"variance run failed: repeat(s) {empty} produced no verdicts; see {run_root}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
