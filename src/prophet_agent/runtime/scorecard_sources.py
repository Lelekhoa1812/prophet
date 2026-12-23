"""Reads the published series the scorecard scores against, each through the project's own fetch layer and host rules.

Motivation: the scorer script held these readers, so the API's daily refresh could not use them. Logic: the same five readers,
moved here unchanged in behaviour. Each source is read on its own; a source that fails is named with its error and its target
is left unscored. A deadline stops the rest of the readers from starting once the time limit has passed. The downloads go
through opendata.market._get, which checks the address, the redirects and the size, as every public download does.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import time
from typing import Callable

from prophet_agent.forecast import candidates as cd
from prophet_agent.opendata import market


def _get(url: str) -> bytes:
    return market._get(url, timeout_s=60, resolver=None)[0]


def _month(d) -> str:
    return dt.date.fromordinal(int(d)).isoformat()[:7]


def _rba(table: str, sid: str) -> dict[str, float]:
    d = cd.parse_rba(_get(cd.RBA_CSV.format(table=table)))[sid]
    return {_month(x): float(v) for x, v in zip(d.days, d.vals)}


def _spx() -> dict[str, float]:
    from prophet_agent.opendata import sp500_long
    return {r["date"][:7]: float(r["value"]) for r in sp500_long.build(_get)["series"] if not r.get("partial")}


def _vn() -> dict[str, float]:
    from prophet_agent.opendata import vn_labour
    return {r["date"][:7]: float(r["value"]) for r in vn_labour.quarterly_unemployment(_get)["series"]}


def _gold() -> dict[str, float]:
    # GOLD missions forecast the World Bank Pink Sheet's monthly average (download_open_data world_bank_pink_sheet,
    # column Gold); the record is scored against the same column, read the same way.
    from prophet_agent.opendata import containers, sources
    body = _get(sources.build_url("world_bank_pink_sheet", {"column": "Gold"}))
    table = containers.select_column(containers.to_csv(body, "xlsx"), "Gold")
    return {r[0][:7]: float(r[1]) for r in list(csv.reader(io.StringIO(table.decode("utf-8"))))[1:] if r[1]}


# The targets the scorer observes, in the order they are read. Each reader returns {YYYY-MM: value}.
READERS: list[tuple[str, Callable[[], dict[str, float]]]] = [
    ("AURATE", lambda: _rba("f1.1", "FIRMMCRT")),
    ("GOLD", _gold),
    ("AUUNEMP", lambda: _rba("h5", "GLFSURSA")),
    ("SPX", _spx),
    ("VNUNEMP", _vn),
]


def observed(deadline: float | None = None, clock: Callable[[], float] = time.time,
             readers: list[tuple[str, Callable[[], dict[str, float]]]] | None = None
             ) -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    """Read every reader. Returns (observed {target: {YYYY-MM: value}}, failed {target: reason}). A reader that starts after
    ``deadline`` is not run and is reported as stopped by the time limit."""
    obs: dict[str, dict[str, float]] = {}
    failed: dict[str, str] = {}
    for name, fn in (READERS if readers is None else readers):
        if deadline is not None and clock() >= deadline:
            failed[name] = "time limit reached before this source was read"
            continue
        try:
            obs[name] = fn()
        except Exception as exc:       # noqa: BLE001 - a source that fails leaves its target unscored, and the report says so
            failed[name] = f"{type(exc).__name__}: {str(exc)[:120]}"
    return obs, failed
