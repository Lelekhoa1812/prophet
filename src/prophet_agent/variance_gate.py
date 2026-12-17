"""Gate on spread (architecture review 3.1; owner decision 2026-12-15).

A repeat summary (scripts/variance_repeats.py --live) is compared with the committed baseline of the measured run. Comparing
spends nothing; making a summary does. The rule, per mission key:

- the summary needs at least as many repeats as the baseline, and every repeat needs a verdict;
- the number of clean runs (no blocking check) must not fall below the baseline's;
- a blocking check that the baseline never saw for that key is a new failure mode and fails, even when the clean count holds.

How often to repeat is the owner's decision; this module only judges a summary it is given.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "tests" / "prophet_agent" / "variance_baseline.json"


def clean_runs(entry: dict) -> int:
    return sum(1 for b in entry.get("blocking_per_repeat") or [] if b == [])


def pass_hat_k(clean: int, runs: int, k: int) -> float | None:
    """Estimate of pass^k over the blocking checks: the chance that k runs drawn from these runs are all clean, as
    C(clean, k) / C(runs, k). None when k is not between 1 and the number of runs. This is the pass rate of the corpus's
    blocking checks, not the agent's task success, and with few runs it only shows whether the answer is stable."""
    if k < 1 or k > runs:
        return None
    return math.comb(clean, k) / math.comb(runs, k)


def baseline_from(summary: dict, run: str | None = None) -> dict:
    """The baseline record for a measured summary (an owner act: it sets what later summaries are held to)."""
    missions = {}
    for key, entry in sorted((summary.get("per_key") or {}).items()):
        runs = entry.get("blocking_per_repeat") or []
        missions[key] = {"runs": len(runs), "clean_runs": clean_runs(entry),
                         "blocking_union": sorted(entry.get("blocking_union") or [])}
    return {"measured_run": run or summary.get("run"), "check_set": summary.get("check_set"),
            "repeats": summary.get("repeats"), "missions": missions}


def load_baseline(path: Path = BASELINE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(baseline: dict, summary: dict) -> list[str]:
    """Reasons the summary fails the baseline; empty when it holds."""
    failures: list[str] = []
    per_key = summary.get("per_key") or {}
    for key, base in sorted((baseline.get("missions") or {}).items()):
        entry = per_key.get(key)
        if entry is None:
            failures.append(f"{key}: not in the summary")
            continue
        runs = entry.get("blocking_per_repeat") or []
        if len(runs) < int(base.get("runs") or 0):
            failures.append(f"{key}: {len(runs)} repeats, the baseline needs {base['runs']}")
            continue
        if any(b is None for b in runs):
            failures.append(f"{key}: a repeat has no verdict")
            continue
        clean = clean_runs(entry)
        if clean < int(base.get("clean_runs") or 0):
            failures.append(f"{key}: {clean} of {len(runs)} runs clean, baseline {base['clean_runs']} of {base['runs']}")
        new = sorted({n for b in runs for n in b} - set(base.get("blocking_union") or []))
        if new:
            failures.append(f"{key}: new blocking check(s) not seen in the baseline: {', '.join(new)}")
    return failures
