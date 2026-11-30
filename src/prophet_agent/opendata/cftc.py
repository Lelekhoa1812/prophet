"""CFTC Commitments of Traders: managed-money positioning in COMEX gold, read keyless as a dated weekly series.

Motivation vs Logic
Motivation (Mission 11, gold research 2026-11-30): central-bank buying and ETF holdings have no keyless machine feed, but the
CFTC publishes weekly futures positioning through a keyless Socrata endpoint (dataset 72hh-3qpy, COMEX gold contract code
088691: 1,067 weekly rows from 2006-06-13 to 2026-11-17 when read). Same-period correlation of managed-money net length with
price is unstable (0.24 since 2017, -0.64 in 2025: altanalytics, read 2026-11-30), so its value is something the backtest, not
the research, must decide.
Logic: the series is managed-money net length (long less short) as a share of open interest, stamped on the day it could first be
read: the report date (a Tuesday) plus three days (the Friday release). One request returns every row.
"""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable

URL = ("https://publicreporting.cftc.gov/resource/72hh-3qpy.json?cftc_contract_market_code=088691"
       "&$select=report_date_as_yyyy_mm_dd,open_interest_all,m_money_positions_long_all,m_money_positions_short_all"
       "&$order=report_date_as_yyyy_mm_dd&$limit=5000")
RELEASE_LAG_DAYS = 3


def parse(body: bytes) -> list[tuple[str, float]]:
    """(date it could first be read, managed-money net length as a share of open interest) per weekly report."""
    rows = json.loads(body)
    if not isinstance(rows, list) or not rows:
        raise ValueError("the CFTC answer holds no rows")
    out = []
    for r in rows:
        try:
            day = dt.date.fromisoformat(str(r["report_date_as_yyyy_mm_dd"])[:10]) + dt.timedelta(days=RELEASE_LAG_DAYS)
            oi = float(r["open_interest_all"])
            net = float(r["m_money_positions_long_all"]) - float(r["m_money_positions_short_all"])
        except (KeyError, ValueError, TypeError):
            continue
        if oi > 0:
            out.append((day.isoformat(), net / oi))
    if len(out) < 100:
        raise ValueError(f"the CFTC answer parsed to only {len(out)} usable rows")
    return out


def fetch_net_share(fetch: Callable[[str], bytes]) -> list[tuple[str, float]]:
    return parse(fetch(URL))
