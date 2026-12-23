"""Which downloaded column a delivered forecast's history came from, proved by its numbers, and how that column is read again.

Motivation: a mission often downloads several files, and the old rule refused any mission with more than one download, which covers
most research missions. The forecast's own history is the evidence: if one downloaded column reproduces its last values, in order,
at one position, that column is the source. Logic: the history's last values (up to 12) must appear contiguously in a column, raw
or as year-on-year percentage change (recomputed from the downloaded level, so the transformation is proved, not assumed). One
clear match is the source. Two or more different matches are ambiguous and the reason says so. A column that matches only with a
transformation we cannot reproduce is not a match. The matched column's last value and date are the last observed figure at the
time the forecast was made, because the history ends there.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import statistics
from typing import Any, Sequence

MIN_MATCH = 4                 # fewer matching values than this cannot tell columns apart
MAX_TAIL = 12                 # the history's last values compared
LAGS = {"monthly": 12, "quarterly": 4, "weekly": 52, "annual": 1}   # year-on-year lag in periods (daily is not offered)
RAW_TOL = 1e-6
PCT_TOL = 0.006               # a year-on-year figure may be kept to two decimals

_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_QUARTER = re.compile(r"^(\d{4})\s*-?\s*Q([1-4])$", re.I)
_YEAR = re.compile(r"^(\d{4})$")


def parse_date(text: str) -> dt.date | None:
    s = (text or "").strip()
    try:
        if m := _DATE.match(s):
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        if m := _MONTH.match(s):
            return dt.date(int(m[1]), int(m[2]), 1)
        if m := _QUARTER.match(s):
            return dt.date(int(m[1]), 3 * (int(m[2]) - 1) + 1, 1)
        if m := _YEAR.match(s):
            return dt.date(int(m[1]), 1, 1)
    except ValueError:
        return None
    return None


def _float(text: str) -> float | None:
    try:
        v = float(str(text).replace(",", "").strip())
    except ValueError:
        return None
    return v if v == v and abs(v) != float("inf") else None


def frequency(dates: Sequence[dt.date]) -> str | None:
    """The series' frequency from the median gap between its dates; None when it is not a regular one."""
    ds = sorted(set(dates))
    if len(ds) < 3:
        return None
    gap = statistics.median((b - a).days for a, b in zip(ds, ds[1:]))
    for name, lo, hi in (("daily", 1, 1), ("weekly", 7, 7), ("monthly", 28, 31), ("quarterly", 89, 92), ("annual", 365, 366)):
        if lo <= gap <= hi:
            return name
    return None


def period_key(d: dt.date, freq: str) -> str:
    if freq == "monthly":
        return f"{d.year:04d}-{d.month:02d}"
    if freq == "quarterly":
        return f"{d.year:04d}-Q{(d.month - 1) // 3 + 1}"
    if freq == "annual":
        return f"{d.year:04d}"
    return d.isoformat()                              # daily and weekly: the date itself


def period_index(key: str, freq: str) -> int:
    """An integer position of a period, so that periods can be compared and counted."""
    if freq == "monthly":
        return int(key[:4]) * 12 + int(key[5:7])
    if freq == "quarterly":
        return int(key[:4]) * 4 + int(key[-1])
    if freq == "annual":
        return int(key[:4])
    d = dt.date.fromisoformat(key)
    return d.toordinal() // (7 if freq == "weekly" else 1)


def period_end(key: str, freq: str) -> dt.date:
    """The last day a period covers. A period is complete once that day has passed."""
    if freq == "monthly":
        y, m = int(key[:4]), int(key[5:7])
        nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
        return nxt - dt.timedelta(days=1)
    if freq == "quarterly":
        y, q = int(key[:4]), int(key[-1])
        nxt = dt.date(y + (q == 4), (q % 4) * 3 + 1, 1)
        return nxt - dt.timedelta(days=1)
    if freq == "annual":
        return dt.date(int(key[:4]), 12, 31)
    d = dt.date.fromisoformat(key)
    return d + dt.timedelta(days=6) if freq == "weekly" else d


def parse_table(text: str) -> dict[str, Any] | None:
    """A CSV table with one date column and numeric columns, as the dataset store writes them. Rows are sorted by date.
    Returns {"date_col", "columns": {name: [float|None]}, "dates": [date], "frequency"} or None when no date column exists."""
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        return None
    head, body = rows[0], [r for r in rows[1:] if any(c.strip() for c in r)]
    if not head or not body:
        return None
    dates_col = None
    for i in range(len(head)):
        cells = [r[i] for r in body if i < len(r) and r[i].strip()]
        if cells and sum(parse_date(c) is not None for c in cells) >= 0.9 * len(cells):
            dates_col = i
            break
    if dates_col is None:
        return None
    parsed = []
    for r in body:
        d = parse_date(r[dates_col]) if dates_col < len(r) else None
        if d is not None:
            parsed.append((d, r))
    parsed.sort(key=lambda x: x[0])
    columns: dict[str, list[float | None]] = {}
    for i, name in enumerate(head):
        if i == dates_col or not name.strip():
            continue
        vals = [_float(r[i]) if i < len(r) else None for _, r in parsed]
        if sum(v is not None for v in vals) >= 0.9 * len(vals) and vals:
            columns[name] = vals
    dates = [d for d, _ in parsed]
    return {"date_col": head[dates_col], "columns": columns, "dates": dates, "frequency": frequency(dates)}


def column_values(table: dict[str, Any], column: str, transform: str) -> tuple[list[float | None], list[str], list[dt.date]] | None:
    """The column's values after the transform, with the period key of each row. ``yoy_pct`` is recomputed from the level:
    the value a period ago must be present and be the period one year earlier (no gap). None when not computable."""
    freq = table.get("frequency")
    if column not in table["columns"] or freq is None:
        return None
    raw = table["columns"][column]
    keys = [period_key(d, freq) for d in table["dates"]]
    if transform == "raw":
        # A missing observation (a FRED holiday marked '.') is not stored in a forecast's history, so the raw comparison runs
        # over the observed values in order, each still carrying its own date.
        trip = [(v, k, d) for v, k, d in zip(raw, keys, table["dates"]) if v is not None]
        return [v for v, _, _ in trip], [k for _, k, _ in trip], [d for _, _, d in trip]
    if transform == "month_last":
        # A daily or weekly series sampled at each month's last observation, as a monthly history is often built.
        if freq not in ("daily", "weekly"):
            return None
        last: dict[str, tuple[float, str, dt.date]] = {}
        for v, d in zip(raw, table["dates"]):
            if v is not None:
                k = period_key(d, "monthly")
                last[k] = (v, k, d)
        ks = sorted(last)
        return [last[k][0] for k in ks], ks, [last[k][2] for k in ks]
    if transform != "yoy_pct" or freq not in LAGS:
        return None
    lag = LAGS[freq]
    idx = [period_index(k, freq) for k in keys]
    out: list[float | None] = []
    for i, v in enumerate(raw):
        j = i - lag
        if j < 0 or v is None or raw[j] in (None, 0) or idx[i] - idx[j] != lag:
            out.append(None)
        else:
            out.append((v / raw[j] - 1.0) * 100.0)
    return out, keys, list(table["dates"])


def _tail_end(h: list[float], vals: list[float | None], tol: float) -> int | None:
    """The one index where the history's last values end in ``vals``, or None when there is no such place or several."""
    k = min(MAX_TAIL, len(h))
    tail = h[-k:]
    ends = []
    for e in range(k - 1, len(vals)):
        seg = vals[e - k + 1:e + 1]
        if all(s is not None and abs(s - t) <= tol * max(1.0, abs(t)) for s, t in zip(seg, tail)):
            ends.append(e)
    return ends[0] if len(ends) == 1 else None


def match(history: Sequence[float], candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Decide the source of a history. ``candidates`` are {"key", "params", "name", "table"} per downloaded table.

    Returns {"match": {"candidate", "column", "transform", "end", "date", "value", "period"} | None, "reason": str | None}.
    Raw columns are tried first; year-on-year only when no raw column matches.
    """
    h = [float(x) for x in history if x is not None]
    if len(h) < MIN_MATCH or not all(x == x for x in h):
        return {"match": None, "reason": "the forecast's history is too short, or has missing values, to prove its source"}
    if not candidates:
        return {"match": None, "reason": "no open-data download in this mission has a table to compare the history with"}
    for transform, tol in (("raw", RAW_TOL), ("month_last", RAW_TOL), ("yoy_pct", PCT_TOL)):
        found = []
        for c in candidates:
            table = c.get("table")
            if not table or table.get("frequency") is None:
                continue
            for column in table["columns"]:
                got = column_values(table, column, transform)
                if got is None:
                    continue
                vals, keys, dates = got
                e = _tail_end(h, vals, tol)
                if e is None:
                    continue
                found.append({"candidate": c, "column": column, "transform": transform, "end": e,
                              "date": dates[e].isoformat(), "value": vals[e], "period": keys[e],
                              "frequency": "monthly" if transform == "month_last" else table["frequency"]})
        if not found:
            continue
        sources = {(f["candidate"]["key"], repr(sorted(f["candidate"]["params"].items())), f["column"], transform)
                   for f in found}
        if len(sources) == 1:
            return {"match": found[0], "reason": None}
        names = sorted({f["candidate"]["name"] + ": " + f["column"] for f in found})
        return {"match": None, "reason": f"{len(sources)} downloaded columns reproduce the forecast's history equally "
                                         f"({'; '.join(names[:4])}), so which one it used is not proved"}
    return {"match": None, "reason": "no downloaded column reproduces the forecast's history, raw or as year-on-year percentage "
                                     "change, so its source is not proved"}
