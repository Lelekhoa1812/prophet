"""The S&P 500 monthly from 1871: Shiller's monthly composite price, then FRED's daily SP500 averaged by month.

Motivation vs Logic
Motivation (round 20261129-163137, SPX): FRED's SP500 series holds ten years of daily closes, so the monthly series had 121
points; a 24-month backtest had 4 origins, the interval calibration refused to run ("121 points leave 2 past windows of 24;
calibration needs at least 6"), and the band ended at 0.42 of the width the options market implies. The evaluator refused
the answer for that band four times. Robert Shiller's monthly data (ie_data.xls) carry the composite price, as the monthly
average of daily closes, from January 1871, but the file is updated with a lag (its last month was September 2024 when this
was written).
Logic: Shiller's column P to the month before FRED's first complete month, then FRED's monthly mean of daily closes. The two
are compared on the months both carry (the median ratio and the largest gap are reported); the splice is refused when they
differ by more than SPLICE_TOLERANCE, since that would mean one of the two is not the same index. The current month is the
mean of the closes so far and is marked partial. Every value is as published; nothing is interpolated.
"""
from __future__ import annotations

import csv
import io
import statistics
from collections.abc import Callable
from datetime import date
from typing import Any

SHILLER_URLS = ("https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/ie_data.xls",
                "http://www.econ.yale.edu/~shiller/data/ie_data.xls")
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500"
SPLICE_TOLERANCE = 0.02          # the median overlap ratio must be within 2 per cent of 1
MIN_DAYS_FOR_MONTH = 15          # a FRED month with fewer closes is not complete, except the current one


def shiller_monthly(body: bytes) -> list[tuple[str, float]]:
    """(YYYY-MM, price) from the Data sheet of ie_data.xls: column 0 is the date as YYYY.MM, column 1 the price P."""
    from python_calamine import CalamineWorkbook
    book = CalamineWorkbook.from_filelike(io.BytesIO(body))
    rows = book.get_sheet_by_name("Data").to_python()
    out: list[tuple[str, float]] = []
    for r in rows:
        if len(r) < 2 or not isinstance(r[0], (int, float)) or not isinstance(r[1], (int, float)):
            continue
        year = int(r[0])
        # 1871.1 is October, written YYYY.MM with the trailing zero dropped by the float.
        month = int(round((float(r[0]) - year) * 100))
        if not (1800 < year < 2200 and 1 <= month <= 12) or r[1] <= 0:
            continue
        out.append((f"{year:04d}-{month:02d}", float(r[1])))
    return out


def fred_monthly(body: bytes, today: str) -> tuple[list[tuple[str, float, int]], str | None]:
    """(YYYY-MM, mean close, closes) per month from FRED's daily CSV, and the first complete month. The current month is
    kept however few its closes; an earlier month with under MIN_DAYS_FOR_MONTH closes (the first, cut by the window) is
    dropped."""
    days: dict[str, list[float]] = {}
    for row in csv.reader(io.StringIO(body.decode("utf-8-sig", errors="replace"))):
        if len(row) < 2 or not row[0][:4].isdigit():
            continue
        try:
            v = float(row[1])
        except ValueError:
            continue                                  # "." marks a holiday
        days.setdefault(row[0][:7], []).append(v)
    months = sorted(days)
    current = today[:7]
    out = [(m, statistics.fmean(days[m]), len(days[m])) for m in months
           if len(days[m]) >= MIN_DAYS_FOR_MONTH or m == current]
    return out, (out[0][0] if out else None)


def build(get: Callable[[str], bytes], today: str | None = None) -> dict[str, Any]:
    """The spliced series, oldest first, with each value's source and the overlap check."""
    today = today or date.today().isoformat()
    failures: list[str] = []
    shiller, shiller_url = None, None
    for url in SHILLER_URLS:
        try:
            shiller = shiller_monthly(get(url))
            shiller_url = url
            break
        except Exception as exc:                      # noqa: BLE001 - the next address is tried
            failures.append(f"{url}: {str(exc)[:120]}")
    fred, first_fred = fred_monthly(get(FRED_URL), today)
    if not fred:
        raise ValueError("FRED's SP500 series returned no closes")
    if not shiller:
        raise ValueError("Shiller's monthly data could not be read: " + "; ".join(failures))
    by_fred = {m: v for m, v, _ in fred}
    overlap = [(m, by_fred[m] / v) for m, v in shiller if m in by_fred]
    if len(overlap) < 12:
        raise ValueError(f"Shiller's data and FRED's overlap in {len(overlap)} months; at least 12 are needed to check the splice")
    ratio = statistics.median(r for _, r in overlap)
    worst = max(overlap, key=lambda mr: abs(mr[1] - 1.0))
    if abs(ratio - 1.0) > SPLICE_TOLERANCE:
        raise ValueError(f"Shiller's price and FRED's monthly mean differ by a median ratio of {ratio:.4f} on {len(overlap)} "
                         "months; they are not the same index, so they are not spliced")
    rows = [{"date": f"{m}-01", "value": round(v, 2), "source": shiller_url} for m, v in shiller if m < first_fred]
    for m, v, n in fred:
        row = {"date": f"{m}-01", "value": round(v, 2), "source": FRED_URL}
        if m == today[:7]:
            row["partial"] = f"mean of {n} closes so far"
        rows.append(row)
    return {"series": rows, "first": rows[0]["date"], "last": rows[-1]["date"], "points": len(rows),
            "splice": {"at": f"{first_fred}-01", "overlap_months": len(overlap), "median_ratio": round(ratio, 5),
                       "largest_gap": {"month": worst[0], "ratio": round(worst[1], 5)}},
            "sources": [shiller_url, FRED_URL], "failures": failures,
            "measure": "S&P 500 composite price, monthly average of daily closes (index points)",
            "source_label": (f"Robert Shiller's monthly data (ie_data.xls) from {rows[0]['date'][:7]} until {first_fred}, then "
                             "FRED SP500 daily closes averaged by month")}
