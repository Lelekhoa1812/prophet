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
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from prophet_agent.config import DATA
from prophet_agent.datasets import DatasetStore
from prophet_agent.forecast import candidates as cd
from prophet_agent.opendata import market
from prophet_agent.opendata import store as _ostore
from prophet_agent.runtime import source_match as sm
from prophet_agent.runtime import track_record as tr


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


BESPOKE = {name for name, _ in READERS}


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


# ---- Re-fetchable open-data sources recorded by missions -------------------------------------------------------------------
# A mission's forecast whose source was proved (runtime.track_record.source_of) is read again through the project's own
# download path: opendata.store.download_to_dataset builds the address from the source table (sources.build_url), fetches it
# through the fetch layer, and stores the processed table. The column and transformation are then recomputed from it.

DEFAULT_CHECKS = DATA / "track_record" / "source_checks.json"
download_to_dataset = _ostore.download_to_dataset      # the seam tests replace; the live call is the project's own


def open_data_groups(records: list[dict]) -> dict[str, dict[str, Any]]:
    """One group per distinct source (key and parameters), holding each recorded target's column, transform and frequency.
    The five targets that have their own readers above are left out."""
    groups: dict[str, dict[str, Any]] = {}
    for r in records:
        d = r.get("source")
        target = r.get("target")
        if not isinstance(d, dict) or d.get("kind") != "open_data" or not target or target in BESPOKE:
            continue
        gid = f"{d['source']}|{json.dumps(d['params'], sort_keys=True)}"
        g = groups.setdefault(gid, {"source": d["source"], "params": d["params"], "targets": {}})
        g["targets"][target] = {"column": d["column"], "transform": d["transform"], "frequency": d["frequency"]}
    return groups


def read_group(group: dict[str, Any], *, as_of: dt.date, root: Path) -> dict[str, dict[str, float]]:
    """Download one source once and return {target: {period: value}} for each of its targets, complete periods only: a period
    is complete when its last day has passed on the day it is read. A target whose column cannot be read raises ValueError."""
    meta = download_to_dataset(group["source"], group["params"], DatasetStore(root), reuse=False)
    table = sm.parse_table((Path(root) / meta["id"] / meta["name"]).read_text(encoding="utf-8", errors="replace"))
    if table is None:
        raise ValueError("the download has no date column")
    out: dict[str, dict[str, float]] = {}
    for target, spec in group["targets"].items():
        got = sm.column_values(table, spec["column"], spec["transform"])
        if got is None:
            raise ValueError(f"column {spec['column']!r} cannot be read as {spec['transform']}")
        vals, keys, _ = got
        out[target] = {k: v for v, k in zip(vals, keys)
                       if v is not None and sm.period_end(k, spec["frequency"]) < as_of}
    return out


def observe_open_data(groups: dict[str, dict[str, Any]], *, deadline: float, clock: Callable[[], float],
                      checks: dict[str, float], root: Path, as_of: dt.date) -> tuple[dict, dict, dict[str, float]]:
    """Read every group, the least recently checked first, until the deadline. Returns (observed, failed, checks)."""
    obs: dict[str, dict[str, float]] = {}
    failed: dict[str, str] = {}
    for gid in sorted(groups, key=lambda g: checks.get(g, 0.0)):
        group = groups[gid]
        if clock() >= deadline:
            for t in group["targets"]:
                failed[t] = "time limit reached before this source was read"
            continue
        try:
            obs.update(read_group(group, as_of=as_of, root=root))
        except Exception as exc:       # noqa: BLE001 - a source that fails leaves its targets unscored, and the report says so
            for t in group["targets"]:
                failed[t] = f"{type(exc).__name__}: {str(exc)[:120]}"
        checks[gid] = clock()          # attempted: it moves to the back of the queue, so a long list is covered in turn
    return obs, failed, checks


def observe_all(deadline: float | None = None, clock: Callable[[], float] = time.time, *,
                records_path: Path | None = None, checks_path: Path | None = None, root: Path | None = None,
                as_of: dt.date | None = None) -> tuple[dict, dict]:
    """Every target: the five bespoke readers, then each recorded open-data source once. Each part has the whole time limit: on a
    busy machine the five alone took four minutes (2026-12-23), which would have left the recorded sources unread every day."""
    started = clock()
    obs, failed = observed(deadline, clock)
    records = tr._read(records_path or tr.PATH)
    groups = open_data_groups(records)
    if not groups:
        return obs, failed
    checks_path = checks_path or DEFAULT_CHECKS
    checks = {k: float(v) for k, v in (json.loads(checks_path.read_text(encoding="utf-8")) if checks_path.exists() else {}).items()}
    tmp = Path(tempfile.mkdtemp(prefix="scorecard-src-"))
    try:
        o, f, checks = observe_open_data(groups, deadline=clock() + deadline - started if deadline is not None else float("inf"), clock=clock,
                                         checks=checks, root=root or tmp, as_of=as_of or dt.date.today())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    checks_path.parent.mkdir(parents=True, exist_ok=True)
    checks_path.write_text(json.dumps(checks, sort_keys=True), encoding="utf-8")
    return {**obs, **o}, {**failed, **f}
