"""A monthly path derived from a quarterly forecast, written by code from the delivered pack, when the goal asks for months.

Motivation vs Logic
Motivation (round 20261130-111357, VNUNEMP): the goal asks for Vietnam's unemployment month by month; the statistics office
publishes it quarterly only. One draft gave a monthly path (Denton disaggregation) and the evaluator judged it met; the next
draft dropped the monthly values and the evaluator refused it ("the delivered forecast is quarterly, not monthly"). Rounds
before had the same back and forth. The monthly values follow from the quarterly forecast; a model retyping them each draft
only loses or changes them.
Logic: when the goal asks for monthly figures and the delivered forecast's steps are quarters, each month carries its
quarter's forecast median and 10-90 range (the quarter's value held for its three months; nothing is interpolated, so no
figure is invented). The table says that no monthly figure is published and how the months were obtained. It is appended
after grounding, like the league table; the composer is told it will be there, and the evaluator's pinned facts say so.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

HEADER = "Monthly path (derived from the quarterly forecast; no monthly figure is published)"
_MONTHLY = re.compile(r"\bmonthly\b|\bmonth[- ]by[- ]month\b|\beach month\b|\bper month\b|\bmonth to month\b", re.I)


def _quarterly(dates: list[str]) -> bool:
    try:
        days = [date.fromisoformat(d[:10]) for d in dates]
    except ValueError:
        return False
    if len(days) < 2:
        return False
    gaps = sorted((b - a).days for a, b in zip(days, days[1:]))
    return 80 <= gaps[len(gaps) // 2] <= 100


def _months_of(day: date) -> list[date]:
    """The three months of the quarter a step's date stands for: a quarter-start stamp (day 1 of Jan, Apr, Jul, Oct)
    starts it; any other stamp ends it."""
    if day.day == 1 and day.month in (1, 4, 7, 10):
        first = day.month
    else:
        first = ((day.month - 1) // 3) * 3 + 1
    return [date(day.year, first + k, 1) for k in range(3)]


def _fmt(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.2f}"


def derived_markdown(history: list[dict], goal: str) -> str:
    """The derived monthly table, or "" when the goal does not ask for months or the delivered forecast is not quarterly."""
    if not _MONTHLY.search(goal or ""):
        return ""
    from prophet_agent.runtime.prediction_quality import delivered_rows
    rows = delivered_rows(history) or []
    if len(rows) < 2 or not all(r.get("date") for r in rows) or not _quarterly([r["date"] for r in rows]):
        return ""
    lines = ["| Month | Quarter | Median | 10-90 range |", "|---|---|---|---|"]
    for r in rows:
        day = date.fromisoformat(r["date"][:10])
        months = _months_of(day)
        quarter = f"{months[0].year}-Q{(months[0].month - 1) // 3 + 1}"
        for m in months:
            lines.append(f"| {m:%Y-%m} | {quarter} | {_fmt(r['point'])} | {_fmt(r['q10'])} to {_fmt(r['q90'])} |")
    return (f"{HEADER}: each month carries its quarter's forecast median and 10-90 range; the quarter's value is held for its "
            "three months and nothing is interpolated.\n\n" + "\n".join(lines))


_MONTH_ROW = re.compile(r"^\s*\|\s*\d{4}-\d{2}(?:-\d{2})?\s*\|")
_TABLE_LINE = re.compile(r"^\s*\|")
_HEADING = re.compile(r"^\s*(?:#{1,6}\s+|\*\*)[^\n]*\bmonth", re.I)


def strip_month_tables(answer: str) -> str:
    """The answer without any markdown table the composer typed with one row per month (a first column of YYYY-MM), and the
    heading line just above it that names months.

    Motivation (round 20261130-153905, VNUNEMP): the composer was told the code appends the monthly table and still typed its
    own, with 3-decimal bounds that widened month by month (2.098 to 2.432 for 2027-01) while the pack's quarter held 2.03 to
    2.59, and ended at 2028-06 instead of 2028-09. Six figures were unverified and two contract checks failed, so the answer
    was partial although the code-written table below it was right. Logic: a table block (consecutive lines starting with '|')
    with at least three rows whose first cell is a month is dropped, with the immediately preceding month heading and note
    line; the code's own table (HEADER) is kept."""
    if not answer:
        return answer
    lines = answer.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if _TABLE_LINE.match(lines[i]):
            j = i
            while j < len(lines) and _TABLE_LINE.match(lines[j]):
                j += 1
            block = lines[i:j]
            if sum(1 for ln in block if _MONTH_ROW.match(ln)) >= 3 and not any(HEADER in ln for ln in out[-3:]):
                # drop a heading or an italic note directly above (blank lines between are kept out too)
                while out and (not out[-1].strip() or _HEADING.match(out[-1]) or out[-1].strip().startswith("*")):
                    out.pop()
                i = j
                continue
            out.extend(block)
            i = j
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)
