"""False-discovery control for a scan over many candidate drivers.

Motivation vs Logic
Motivation (Mission 11, audit of driver_scan_tool, 2026-11-30): the scan scores each driver in its own lab call, so the lab's
Holm step spans one treatment and nothing corrects across the five drivers; the permutation p-value used when the series is
too short for the lab shuffled changes iid, which destroys the driver's autocorrelation and understates the p-value. With a
catalogue of 20 series per target, about one false adoption is expected at alpha 0.05 (N * alpha) unless the family is
corrected.
Logic: Benjamini-Hochberg adjusted p-values (q-values) over every driver that was fetched, aligned and scored; a driver the
lab adopted stays adopted only if its q-value is at most ADOPT_Q. The short-series association test shifts the driver's
changes circularly instead of shuffling them, so each series keeps its own dependence. Both are deterministic given the seed.
"""
from __future__ import annotations

import numpy as np

ADOPT_Q = 0.10        # false-discovery rate for adopting a driver among those tested
MIN_SHIFT = 2


def bh_adjust(p: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg adjusted p-values, monotone, capped at 1; None stays None and does not count in the family."""
    idx = [i for i, v in enumerate(p) if v is not None]
    out: list[float | None] = [None] * len(p)
    if not idx:
        return out
    vals = np.array([float(p[i]) for i in idx])
    m = vals.size
    order = np.argsort(vals, kind="stable")
    ranked = vals[order] * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    for pos, o in enumerate(order):
        out[idx[o]] = float(min(1.0, adj[pos]))
    return out


def circular_shift_test(target_changes: list[float], driver_changes: list[float], n_perm: int = 0,
                        seed: int = 0) -> dict | None:
    """Change correlation with a two-sided p-value over every circular shift of the driver's changes, or None.

    There are only n - 2*MIN_SHIFT + 1 distinct shifts, so the smallest p-value is 1 / (that many + 1), reported as
    ``p_floor``: a first version that drew 199 random shifts reported p-values down to 0.005 from 56 distinct shifts and
    adopted 30 % of null replicates (BH at q 0.10, 20 pure-noise drivers). Enumerating the shifts is exact and deterministic;
    ``n_perm`` and ``seed`` are kept for callers and unused."""
    dt, dd = np.asarray(target_changes, float), np.asarray(driver_changes, float)
    n = dd.size
    if n != dt.size or n < 8 or n <= 2 * MIN_SHIFT + 1 or dt.std() == 0 or dd.std() == 0:
        return None
    r = float(np.corrcoef(dt, dd)[0, 1])
    shifts = range(MIN_SHIFT, n - MIN_SHIFT + 1)
    hits = 0
    for s in shifts:
        c = np.corrcoef(dt, np.roll(dd, s))[0, 1]
        if np.isfinite(c) and abs(c) >= abs(r) - 1e-12:
            hits += 1
    total = len(shifts)
    return {"change_corr": round(r, 3), "p_value": round((hits + 1) / (total + 1), 4), "changes": n,
            "permutations": total, "p_floor": round(1 / (total + 1), 4)}


def expected_false_adoptions(n_tested: int, alpha: float = 0.05) -> float:
    return round(n_tested * alpha, 2)
