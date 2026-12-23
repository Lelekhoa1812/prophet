"""Trading calendars read from the data: which exchange's holidays a business-day series skips.

Motivation vs Logic
Motivation: a series observed on trading days only has gaps on weekends and on its market's holidays. Mapping forecast steps to
dates with a plain Monday-to-Friday calendar puts a step on a holiday (live: a WTI forecast labelled 26 Nov 2026, US Thanksgiving,
as trading day 7), so every later date is off by one and the "20 trading days" the person asked for ends a day early.
Logic: for each candidate exchange calendar, take its weekday holidays inside the history's span and measure the share that the
history does not contain. The calendar whose holidays are missing most often, with enough holidays to judge, is the series' own
calendar. Its future holidays are then skipped. When no calendar is clearly followed, plain weekdays are used and that is said.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Iterable

import numpy as np

CANDIDATES = ("NYSE", "ECB", "LSE", "JPX", "TSX", "ASX", "HKEX", "SSE")
MIN_HOLIDAYS = 8          # weekday holidays inside the history needed before a calendar can be judged
MIN_ABSENT_SHARE = 0.8    # share of those holidays the history must skip for the calendar to count as followed


def _weekday_holidays(code: str, years: Iterable[int]) -> set[date]:
    import holidays
    try:
        cal = holidays.financial_holidays(code, years=list(years))
    except (NotImplementedError, KeyError, AttributeError):
        return set()
    return {d for d in cal if d.weekday() < 5}


def _as_date(d: Any) -> date:
    """A calendar day from a date, a datetime (or pandas Timestamp), a numpy datetime64 or an ISO string.

    Motivation vs Logic
    Motivation: a datetime is also a date, so it was kept as a datetime; the comparison with the holiday dates then raised a
    TypeError, and a numpy datetime64 or an ISO string had no .date() at all (R6m probe, synthetic).
    Logic: a datetime is reduced to its day first; anything else goes through numpy's day type, which reads both ISO strings
    and datetime64 values.
    """
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return np.datetime64(d, "D").astype(date)


def infer_calendar(observed: Iterable[date]) -> dict:
    """The exchange calendar a business-day history follows, measured. Returns {"calendar": code or None, "absent_share": float,
    "holidays_checked": int, "scores": {code: share}}. ``observed`` is the dates that carry a value."""
    days = sorted({_as_date(d) for d in observed})
    if len(days) < 60:
        return {"calendar": None, "absent_share": 0.0, "holidays_checked": 0, "scores": {}, "reason": "fewer than 60 dates"}
    first, last, have = days[0], days[-1], set(days)
    years = range(first.year, last.year + 1)
    best, scores = None, {}
    for code in CANDIDATES:
        hols = [d for d in _weekday_holidays(code, years) if first <= d <= last]
        if len(hols) < MIN_HOLIDAYS:
            continue
        share = sum(d not in have for d in hols) / len(hols)
        scores[code] = round(share, 3)
        if share >= MIN_ABSENT_SHARE and (best is None or share > best[1] or (share == best[1] and len(hols) > best[2])):
            best = (code, share, len(hols))
    if best is None:
        return {"calendar": None, "absent_share": 0.0, "holidays_checked": 0, "scores": scores,
                "reason": "no exchange calendar's holidays are consistently missing; plain weekdays used"}
    return {"calendar": best[0], "absent_share": round(best[1], 3), "holidays_checked": best[2], "scores": scores}


def next_trading_days(last: date, n: int, calendar: str | None,
                      closed_weekdays: frozenset[int] = frozenset({5, 6})) -> list[date]:
    """The ``n`` days after ``last`` on which the series trades: not a closed weekday (Saturday and Sunday by default; Monday
    is 0, Sunday is 6) and not a holiday of ``calendar`` when one is given."""
    years = range(last.year, last.year + 3 + n // 200)
    skip = _weekday_holidays(calendar, years) if calendar else set()
    out, d = [], last
    while len(out) < n:
        d += timedelta(days=1)
        if d.weekday() not in closed_weekdays and d not in skip:
            out.append(d)
    return out


def quarter_names(dates: list[str]) -> list[str] | None:
    """Each date as its quarter in words, "December quarter 2026 (Oct to Dec)", for a quarterly series. None for any other step.

    Publishers stamp the same quarter 2026-10-01 or 2026-12-01 or 2026-12-31, so a bare date does not say which quarter a
    figure is for (inflation, 2026-12-23). A series stamped mid-quarter or on a broken year has no safe name and gets none."""
    try:
        days = [date.fromisoformat(str(d)[:10]) for d in dates]
    except ValueError:
        return None
    if len(days) < 2 or any(not 85 <= (b - a).days <= 95 for a, b in zip(days, days[1:])):
        return None
    months = {d.month for d in days}
    if not (months <= {3, 6, 9, 12} or (months <= {1, 4, 7, 10} and all(d.day == 1 for d in days))):
        return None
    spans = (("March", "Jan to Mar"), ("June", "Apr to Jun"), ("September", "Jul to Sep"), ("December", "Oct to Dec"))
    return [f"{name} quarter {d.year} ({span})" for d in days for name, span in [spans[(d.month - 1) // 3]]]
