"""A bounded analyst overlay: a signal ledger, a capped centre adjustment and a scoring step.

Motivation vs Logic
Motivation (Mission 11, owner decision 2026-11-30): non-direct signals (a policy shift, an election result, a trade deadline) bear
on a forecast but are not in any model's inputs. Judgemental adjustments of statistical forecasts help on average when large and
hurt when small, and upward ones hurt more often (Fildes, Goodwin, Lawrence and Nikolopoulos 2009, abstract read 2026-11-30).
The owner chose: the adjustment is capped at a quarter of the 10-90 half-width until its record is scored and shown to help.
Logic: each signal states a direction, a size as a share of the half-width, a source and its date. The applied shift is
sign * min(cap * half_width, LAM * |raw size|) at each horizon, labelled judgement. Every adjustment is written to a ledger with
the unadjusted centre. When the outcome date passes, ``score`` marks it helped (the adjusted centre was closer to the outcome)
or not. The cap per direction follows a Beta(5, 5) posterior on "helped": it rises towards CAP_MAX only with n >= 30 scored rows
and P(helps more often than not) >= 0.9, and is suspended at n >= 20 with P(hurts more often than not) >= 0.9. The ceiling is
the owner's, not fitted. Without outcomes, the cap stays at CAP_BASE.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

CAP_BASE = 0.25
CAP_MAX = 0.50
LAM = 0.5                     # shrinkage on the stated size before any record exists
PRIOR = (5.0, 5.0)            # Beta prior on P(an adjustment helps)
RAISE_N, SUSPEND_N = 30, 20
RAISE_Q = 0.90
LABEL = "judgement"
DIRECTIONS = {"up": 1.0, "down": -1.0}


@dataclass
class Signal:
    signal: str                 # what was observed, in words
    direction: str              # "up" or "down" for the target's level
    size: float                 # share of the 10-90 half-width the analyst argues for (0 to 1)
    source_url: str
    source_date: str            # ISO date the source was read
    family: str = ""            # the driver family it belongs to


def _post(k: int, n: int) -> tuple[float, float]:
    """P(p > 0.5) and P(p < 0.5) under Beta(PRIOR + k, PRIOR + n - k), by seeded Monte Carlo."""
    rng = np.random.default_rng(0)
    draws = rng.beta(PRIOR[0] + k, PRIOR[1] + n - k, 40000)
    return float((draws > 0.5).mean()), float((draws < 0.5).mean())


def cap_fraction(k: int, n: int) -> float:
    """The cap, as a share of the half-width, after k helped of n scored adjustments in one direction."""
    if n >= SUSPEND_N and _post(k, n)[1] >= RAISE_Q:
        return 0.0
    if n >= RAISE_N:
        q_up = _post(k, n)[0]
        if q_up >= RAISE_Q:
            return CAP_BASE + (CAP_MAX - CAP_BASE) * min(1.0, (q_up - RAISE_Q) / 0.09)
    return CAP_BASE


def validate(sig: Signal) -> None:
    if sig.direction not in DIRECTIONS:
        raise ValueError("direction must be 'up' or 'down'")
    if not (0.0 < sig.size <= 1.0):
        raise ValueError("size is a share of the half-width, above 0 and at most 1")
    if not sig.source_url.startswith("http") or not sig.source_date or not sig.signal.strip():
        raise ValueError("a signal needs its words, a source address and the date the source was read")


def apply(centre: np.ndarray, half_width: np.ndarray, signals: list[Signal],
          record: dict[str, tuple[int, int]] | None = None, lam: float = LAM) -> dict[str, Any]:
    """The adjusted centre path. ``record`` is {"up": (helped, scored), "down": (helped, scored)} from the ledger."""
    centre, half_width = np.asarray(centre, float), np.asarray(half_width, float)
    if centre.shape != half_width.shape or (half_width < 0).any():
        raise ValueError("centre and half_width must match and half_width must not be negative")
    for s in signals:
        validate(s)
    record = record or {}
    raw = {d: sum(s.size for s in signals if s.direction == d) for d in DIRECTIONS}
    net = raw["up"] - raw["down"]
    if net == 0:
        shift = np.zeros_like(centre)
        direction, cap = "none", 0.0
    else:
        direction = "up" if net > 0 else "down"
        k, n = record.get(direction, (0, 0))
        cap = cap_fraction(k, n)
        shift = DIRECTIONS[direction] * np.minimum(cap * half_width, lam * abs(net) * half_width)
    return {"label": LABEL, "direction": direction, "cap": round(cap, 4), "lam": lam, "net_size": round(net, 4),
            "base": centre.tolist(), "adjusted": (centre + shift).tolist(), "shift": shift.tolist(),
            "signals": [asdict(s) for s in signals]}


class Ledger:
    """An append-only JSON-lines file of adjustments and, once scored, their outcomes."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def write(self, row: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    def add(self, target: str, made_on: str, dates: list[str], adj: dict[str, Any]) -> dict[str, Any]:
        """Record an adjustment; ``dates`` are the outcome date of each horizon step."""
        if len(dates) != len(adj["base"]):
            raise ValueError("one outcome date per horizon step")
        row = {"kind": "adjustment", "id": f"{target}-{made_on}-{len(self.rows())}", "target": target, "made_on": made_on,
               "dates": dates, **adj, "status": "open"}
        self.write(row)
        return row

    def scored(self, target: str) -> dict[str, tuple[int, int]]:
        """{direction: (helped, scored)} from the outcome rows of one target."""
        out = {"up": [0, 0], "down": [0, 0]}
        for r in self.rows():
            if r.get("kind") == "outcome" and r.get("target") == target and r.get("direction") in out:
                out[r["direction"]][1] += 1
                out[r["direction"]][0] += int(bool(r["helped"]))
        return {d: (v[0], v[1]) for d, v in out.items()}

    def score(self, target: str, observed: dict[str, float], today: str) -> list[dict[str, Any]]:
        """Score every open adjustment of a target whose outcome dates have all passed and have an observation. An adjustment
        helped when its mean absolute error against the outcomes was below the unadjusted centre's."""
        rows = self.rows()
        done = {r["adjustment_id"] for r in rows if r.get("kind") == "outcome"}
        new = []
        for r in rows:
            if r.get("kind") != "adjustment" or r["target"] != target or r["id"] in done or r["direction"] == "none":
                continue
            if any(d > today or d not in observed for d in r["dates"]):
                continue
            act = np.array([observed[d] for d in r["dates"]], float)
            e0, e1 = float(np.abs(act - np.array(r["base"])).mean()), float(np.abs(act - np.array(r["adjusted"])).mean())
            out = {"kind": "outcome", "adjustment_id": r["id"], "target": target, "direction": r["direction"],
                   "base_mae": round(e0, 6), "adjusted_mae": round(e1, 6), "helped": e1 < e0, "scored_on": today}
            self.write(out)
            new.append(out)
        return new
