"""The adjustment ledger: every scenario-weighted forecast is written down beside the unadjusted pack, to be scored later.

Motivation vs Logic
Motivation (Mission 11, M11-8, owner decision 2026-11-30): a judgemental adjustment of a statistical forecast earns trust only
from a scored record (Fildes, Goodwin, Lawrence and Nikolopoulos 2009: large adjustments help on average, small ones hurt,
upward ones hurt more often). Until now the shifts of scenario_forecast were applied and forgotten.
Logic: when a mission ends with a successful scenario_forecast, one row is appended to ``data/overlay/ledger.jsonl`` through the
overlay module's ledger: the target, the date made, the outcome date of each step, the pack's unadjusted centre and the
scenario-weighted centre, the direction of the last step's shift, and each scenario's probability, label (market, model or
judgement) and evidence. A row per pack (never twice). ``Ledger.score`` marks a row helped when the adjusted centre's mean
absolute error against the outcomes was below the unadjusted one; the scoring job runs once outcomes exist. Nothing here changes
a forecast; it records one.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from prophet_agent.config import DATA
from prophet_agent.forecast import overlay

LEDGER_PATH = DATA / "overlay" / "ledger.jsonl"


def _newest_scenario(history: list[dict]) -> dict | None:
    for h in reversed(history):
        if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == "scenario_forecast" and "error" not in h:
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            if isinstance(full, dict) and isinstance(full.get("forecast"), dict) and isinstance(full.get("pack"), str):
                return full
    return None


def record(history: list[dict], target: str, today: str, path: Path | None = None) -> dict | None:
    """Append the newest scenario forecast of the mission to the ledger (once per pack); the row, or None when there is none,
    it has no dated steps or the pack's unadjusted centre cannot be read."""
    full = _newest_scenario(history)
    if not full or not target:
        return None
    fc = full["forecast"]
    dates, adjusted = fc.get("future_dates"), fc.get("point")
    if not (isinstance(dates, list) and isinstance(adjusted, list) and len(dates) == len(adjusted) > 0):
        return None
    try:
        from prophet_agent.tools.fundamentals_tool import _pack_input
        base = [float(v) for v in _pack_input(full["pack"])["point"]]
    except Exception:                 # noqa: BLE001 - an unreadable pack is not recorded
        return None
    if len(base) != len(adjusted):
        return None
    ledger = overlay.Ledger(path or LEDGER_PATH)
    if any(r.get("pack") == full["pack"] for r in ledger.rows()):
        return None
    shift = [float(a) - float(b) for a, b in zip(adjusted, base)]
    last = shift[-1]
    scen = [{k: s.get(k) for k in ("name", "probability", "probability_source", "evidence", "last_shift")}
            for s in full.get("scenarios") or [] if isinstance(s, dict)]
    labels = sorted({str(s.get("probability_source") or "judgement") for s in scen})
    adj = {"label": "+".join(labels) or overlay.LABEL, "direction": "up" if last > 0 else "down" if last < 0 else "none",
           "cap": None, "lam": None, "net_size": round(last, 6), "base": base, "adjusted": [float(v) for v in adjusted],
           "shift": shift, "signals": scen, "pack": full["pack"]}
    # Mission 20 stage zero: what judgement held and how far it moved the forecast, so a scored record can earn it weight.
    jw = full.get("judgement_weight")
    if isinstance(jw, dict):
        adj["judgement"] = {k: jw.get(k) for k in ("stage", "judgement_total", "base_case", "divergence_nats", "budget_nats",
                                                   "tails_moved_share", "capped") if k in jw}
    return ledger.add(target, today, [str(d) for d in dates], adj)
