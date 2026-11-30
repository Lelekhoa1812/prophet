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
HELD_OUT_SHARE = 1 / 3   # the latest share of the walk-forward folds is the period a driver is confirmed on
HELD_OUT_MIN = 3         # fewer later folds than this cannot confirm anything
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


def confirm_held_out(fold_diffs: list[float] | None, share: float = HELD_OUT_SHARE, min_folds: int = HELD_OUT_MIN) -> dict:
    """Does a driver that was chosen on the whole walk-forward also help on its latest folds?

    Mission 11, M11-3: a discovered series is scored on a period after the one it was chosen on and adopted only if it helps
    there. ``fold_diffs`` are the per-fold MASE differences against the series without the driver, oldest origin first
    (positive: the driver has the lower error). The latest ``share`` of the folds, at least ``min_folds``, is the held-out
    period; it confirms when the driver wins more than half of those folds and its mean difference is positive. Returns
    {confirmed, folds, wins, mean_diff, reason}; with too few folds it does not confirm."""
    d = [float(x) for x in (fold_diffs or []) if x is not None and np.isfinite(x)]
    k = max(min_folds, int(round(len(d) * share)))
    if len(d) < 2 * min_folds:
        return {"confirmed": False, "folds": len(d), "wins": None, "mean_diff": None,
                "reason": f"{len(d)} folds, too few to hold out the latest {min_folds} and still choose on the earlier ones"}
    late = d[-k:]
    wins, mean = int(sum(x > 0 for x in late)), float(np.mean(late))
    ok = wins * 2 > len(late) and mean > 0
    return {"confirmed": ok, "folds": len(late), "wins": wins, "mean_diff": round(mean, 4),
            "reason": (f"on the latest {len(late)} folds the driver wins {wins} and its mean MASE difference is {mean:+.4f}"
                       + ("" if ok else "; not confirmed after the period it was chosen on"))}
