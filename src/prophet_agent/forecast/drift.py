"""Band drift: do later actuals fall outside a forecast's 10 to 90 percent band more or less often than the 20 percent it claims?

Motivation: a forecast band that was calibrated on past windows can stop matching the data. A band that is too narrow makes
every decision that uses it over-confident, and the backtest only shows the past. The check compares what happened since
the forecast was issued with what the band promised.
Logic: each matured step (one with an actual value) is either outside the band or not. Under a calibrated 80 percent band
the count outside is Binomial(n, 0.2). The two-sided binomial p-value is twice the smaller tail, capped at 1. Fewer than
MIN_STEPS matured steps is too early to judge. A p-value below ALPHA is drift, in the direction of the breaches.
The rule reads only the band it is given and never refits anything.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

NOMINAL_OUTSIDE = 0.2      # the 10 to 90 percent band leaves 20 percent outside when calibrated
MIN_STEPS = 8             # below this, a count of breaches cannot separate drift from chance
ALPHA = 0.05


def binom_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p), exact."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return float(sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def _lower(k: int, n: int, p: float) -> float:
    """P(X <= k)."""
    return 1.0 - binom_tail(k + 1, n, p)


def checkability(res: dict[str, Any]) -> tuple[bool, str | None]:
    """Whether a stored timesfm_forecast result has a 10 to 90 percent band that can be checked, and why not if it has not."""
    if "median_point" in res:
        return False, "lumpy demand: its band sits on a median, not on the expected volume"
    q = res.get("quantiles") or {}
    point = res.get("point") or []
    if not point:
        return False, "it has no forecast steps to check"
    if not (q.get("0.1") and q.get("0.9")) or len(q["0.1"]) != len(point) or len(q["0.9"]) != len(point):
        return False, "it has no 10 to 90 percent band"
    return True, None


def band_drift(actual: Sequence[float | None], q10: Sequence[float], q90: Sequence[float], *,
               alpha: float = ALPHA, min_steps: int = MIN_STEPS) -> dict[str, Any]:
    """Score the band for the steps that have an actual value. Raises ValueError for a band that is not q10 <= q90 or whose
    length differs from the horizon."""
    if not (len(actual) == len(q10) == len(q90)):
        raise ValueError("actuals and both band edges must cover the same horizon")
    if any(lo > hi for lo, hi in zip(q10, q90)):
        raise ValueError("a band's lower edge is above its upper edge")
    matured = [(a, lo, hi) for a, lo, hi in zip(actual, q10, q90) if a is not None and math.isfinite(a)]
    n = len(matured)
    above = sum(1 for a, _, hi in matured if a > hi)
    below = sum(1 for a, lo, _ in matured if a < lo)
    k = above + below
    base = {"horizon": len(actual), "matured": n, "breaches": k, "above": above, "below": below,
            "expected_share": NOMINAL_OUTSIDE, "breach_share": round(k / n, 4) if n else None}
    if n < min_steps:
        return {**base, "verdict": "too_early", "p_value": None,
                "reading": f"Only {n} of {len(actual)} steps have happened, too few to judge the band (at least {min_steps})."}
    p = min(1.0, 2 * min(binom_tail(k, n, NOMINAL_OUTSIDE), _lower(k, n, NOMINAL_OUTSIDE)))
    share = f"{round(100 * k / n)}%"
    if p >= alpha:
        verdict = "in_band"
        reading = f"{k} of {n} actuals fell outside the 80% band ({share}; 20% is expected). Consistent with the band."
    elif k / n > NOMINAL_OUTSIDE:
        verdict = "too_narrow"
        side = "split evenly between above and below it" if above == below else \
            f"mostly {'above' if above > below else 'below'} it"
        reading = (f"{k} of {n} actuals fell outside the 80% band ({share}; 20% is expected), {side}. "
                   "The band is too narrow for what is happening now.")
    else:
        verdict = "too_wide"
        reading = (f"Only {k} of {n} actuals fell outside the 80% band ({share}; 20% is expected). "
                   "The band is wider than the data needs.")
    return {**base, "verdict": verdict, "p_value": round(p, 6), "reading": reading}
