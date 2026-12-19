"""A data-quality profile of the history a forecast is made from, recorded with the forecast before the model reads it.

Motivation: the forecast tool read a history with a filled stretch, repeated dates or a missing period without saying so;
the only checks ran after the forecast, on its shape. A planner or reader could not tell that the numbers themselves were
suspect. The profile names what is wrong with the history and leaves the decision to the reader.
Logic: it warns and never refuses. Thresholds: a filled stretch is three or more identical values at the end, when the
end is above the series' floor (a count that is legitimately zero for weeks is not filled). A missing period is a gap
between consecutive distinct dates longer than one and a half times the median gap. Dates are used only when they parse
and match the values in number; otherwise only the values are checked, and the profile says which.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Sequence

import numpy as np

from .health import _constant_tail

FILLED_RUN = 3          # identical values at the end that count as a filled stretch
GAP_FACTOR = 1.5        # a date gap longer than this many typical steps has missing periods


def _parse(dates: Sequence[str]) -> list[dt.date] | None:
    try:
        return [dt.date.fromisoformat(str(d)[:10]) for d in dates]
    except ValueError:
        return None


def profile(values: Any, dates: Sequence[str] | None = None) -> dict[str, Any]:
    x = np.asarray(values, dtype=float)
    issues: list[str] = []
    out: dict[str, Any] = {"n_points": int(len(x)), "dates": "not given", "issues": issues}
    tail = _constant_tail(x)
    if tail >= FILLED_RUN:
        issues.append(f"the last {tail} values are identical: a filled stretch, not a measurement; "
                      "check the source before reading the forecast")
    if dates is not None:
        parsed = _parse(dates) if len(dates) == len(x) else None
        if parsed is None:
            out["dates"] = "unreadable"
        else:
            out["dates"] = "checked"
            dupes = len(parsed) - len(set(parsed))
            if dupes:
                issues.append(f"{dupes} repeated date{'s' if dupes != 1 else ''}: the same period appears more than once")
            disorder = sum(1 for a, b in zip(parsed, parsed[1:]) if b < a)
            if disorder:
                issues.append(f"{disorder} date{'s' if disorder != 1 else ''} out of order: the history is not in time order")
            distinct = sorted(set(parsed))
            gaps = np.array([(b - a).days for a, b in zip(distinct, distinct[1:])], dtype=float)
            if gaps.size:
                # A trading-day history has a 3-day gap at every weekend. Where every date is a weekday and the usual gap is
                # a day or two, a gap is counted in business days, so a weekend is not a missing period.
                if all(d.weekday() < 5 for d in distinct) and float(np.median(gaps)) <= 3:
                    gaps = np.array([np.busday_count(a, b) for a, b in zip(distinct, distinct[1:])], dtype=float)
                typical = float(np.median(gaps))
                if typical > 0:
                    missing = int(sum(round(g / typical) - 1 for g in gaps if g > GAP_FACTOR * typical))
                    if missing:
                        issues.append(f"{missing} period{'s' if missing != 1 else ''} missing between dates")
    out["verdict"] = "warnings" if issues else "ok"
    return out


def warnings_of(result: Any) -> list[str]:
    """The issues a stored forecast recorded about its history, or none. A forecast stored before the profile existed has none."""
    dq = (result or {}).get("data_quality") or {}
    return list(dq.get("issues") or []) if dq.get("verdict") == "warnings" else []
