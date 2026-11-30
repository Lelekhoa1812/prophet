"""The driver scan's verdicts as a block written by code from the stored scan, appended to the answer.

Motivation vs Logic
Motivation (live round 20261130-163155, GOLD): the harness ran driver_scan (twelve drivers, each scored walk-forward against the
same model without it, with a false-discovery correction across all twelve), yet the answer said "no primary-source current
readings for VIX, high-yield spread, NFCI ..." and listed ten driver families as "partial". The measured result, that every
driver tested either did nothing or made the forecast worse, never reached the reader. The owner's ship gate asks each answer to
quantify at least four fundamentals families, each with a measured effect or an explicit "tested, no effect".
Logic: the newest successful driver_scan is read from the ledger and written as a table (family, driver, periods, MASE gain, windows
won, decision) with the correction's totals, after grounding, like the monthly path and the league table. The composer is told it
will be there and not to retype the scan's figures. Every figure in it is a stored one.
"""
from __future__ import annotations

from typing import Any

HEADER = "Driver scan (written by code from the stored scan)"


def _scan(history: Any) -> dict | None:
    from prophet_agent.runtime.prediction_quality import _flatten, _ok_result
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "driver_scan")
        if not isinstance(r, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else r
        rows = full.get("drivers")
        if isinstance(rows, list) and rows and all(isinstance(x, dict) for x in rows):
            return full
    return None


def _pct(v: Any) -> str:
    return f"{float(v):+.1f}%" if isinstance(v, (int, float)) else "n/a"


def families(history: Any) -> list[str]:
    """The families the stored scan scored, in order of first appearance."""
    scan = _scan(history)
    out: list[str] = []
    for d in (scan or {}).get("drivers") or []:
        fam = str(d.get("family") or "")
        if fam and fam not in out:
            out.append(fam)
    return out


def table_markdown(history: Any) -> str:
    """The scan block, or "" when no scan with scored drivers is stored."""
    scan = _scan(history)
    if scan is None:
        return ""
    rows = [d for d in scan["drivers"] if isinstance(d.get("verdict"), dict)]
    if not rows:
        return ""
    fam = scan.get("family") if isinstance(scan.get("family"), dict) else {}
    tested = fam.get("tested") if isinstance(fam.get("tested"), int) else len(rows)
    adopted = [d for d in rows if d["verdict"].get("decision") == "adopt"]
    dropped = fam.get("dropped_by_correction") or []
    unconfirmed = fam.get("dropped_by_held_out") or []
    fams = families(history)
    horizon = rows[0].get("horizon_scored")
    folds = rows[0]["verdict"].get("folds")
    lines = [f"{HEADER}: {tested} outside drivers across {len(fams)} families ({', '.join(f.replace('_', ' ') for f in fams)}) "
             f"were each added to the forecast model as a covariate, shifted one period so it was known at the origin, and "
             f"scored on {folds} past windows (horizon {horizon}) against the same model without it. A negative gain means the "
             f"driver made the forecast worse. The false-discovery correction spans all {tested} drivers (measured on the "
             "series' own history)."]
    if adopted:
        lines.append("Adopted: " + "; ".join(
            f"{d.get('label')} (MASE gain {_pct(d['verdict'].get('mase_gain_pct'))}, q {d['verdict'].get('q_value')})"
            for d in adopted) + ".")
    else:
        lines.append("None improved the forecast on the corrected test, so no driver moved the centre line."
                     + (f" {len(dropped)} passed the uncorrected test and were dropped by the correction." if dropped else "")
                     + (f" {len(unconfirmed)} passed the corrected test but did not help on the latest windows, the period after "
                        "the earlier ones they were chosen on, and were dropped." if unconfirmed else ""))
    lines += ["", "| Family | Driver | Periods | MASE gain | Windows won | Decision |", "|---|---|---|---|---|---|"]
    for d in rows:
        v = d["verdict"]
        wins = f"{v.get('wins')}/{v.get('folds')}" if isinstance(v.get("wins"), int) else "n/a"
        lines.append(f"| {str(d.get('family') or '').replace('_', ' ')} | {d.get('label')} [{d.get('id')}] | {d.get('points')} "
                     f"| {_pct(v.get('mase_gain_pct'))} | {wins} | {v.get('decision')} |")
    skipped = [n for n in (scan.get("not_scored") or []) if isinstance(n, dict)]
    if skipped:
        lines += ["", "Not scored: " + "; ".join(f"{n.get('id')} ({str(n.get('reason') or '')[:90]})" for n in skipped[:8]) + "."]
    return "\n".join(lines)
