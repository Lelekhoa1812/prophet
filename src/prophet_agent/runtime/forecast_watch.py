"""Forecast watches: a saved forecast step the person follows, checked when new data arrives in its source run.

Motivation: a forecast is only useful when the next figure is compared with its band, and nobody had to remember to look.
Logic: a watch is one stored forecast step (mission and step). A forecast recorded with a source that can be read again is compared
with the values the daily refresh fetched (evaluate_record). For any other, each check re-reads the forecast's source run (a local file, so
no network call), takes the values after the forecast's history as its actuals (forecast.tracking refuses any alignment it
cannot prove), and compares each arrived actual with the stored 10 to 90 range. The state is "waiting" (no step has arrived;
the next expected date is given when the forecast is dated), "inside", "outside" (which step, its date, and by how much in the
series' own units) or "unavailable" (with the reason). A notice is written once for each change of state, never on each check.
Watches are stored durably in one JSON file; adding one twice is harmless; a deleted mission's watch is removed.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import threading
from pathlib import Path
from typing import Any, Callable

from prophet_agent.config import DATA
from prophet_agent.forecast.drift import checkability
from prophet_agent.forecast.tracking import aligned_actuals, unread_words

PATH = DATA / "track_record" / "forecast_watches.json"
STATES = ("waiting", "inside", "outside", "unavailable")
_LOCK = threading.Lock()


def watch_id(mission_id: str, step: int) -> str:
    return hashlib.sha256(f"{mission_id}|{int(step)}".encode("utf-8")).hexdigest()[:16]


def _iso(now: float) -> str:
    return dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(timespec="seconds")


def _load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    return [w for w in doc.get("watches", []) if isinstance(w, dict)] if isinstance(doc, dict) else []


def _save(path: Path, watches: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"watches": watches}, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def list_watches(path: Path | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        return _load(path or PATH)


def add(mission_id: str, step: int, *, path: Path | None = None, now: float | None = None) -> dict[str, Any]:
    """Watch a stored forecast step. Adding a step already watched returns the existing watch unchanged."""
    import time
    path = path or PATH
    wid = watch_id(mission_id, step)
    with _LOCK:
        watches = _load(path)
        for w in watches:
            if w["id"] == wid:
                return w
        w = {"id": wid, "mission_id": mission_id, "step": int(step), "added_at": _iso(now or time.time()),
             "state": None, "message": None, "next_date": None, "checked_at": None, "notice": None}
        watches.append(w)
        _save(path, watches)
        return w


def remove(wid: str, *, path: Path | None = None) -> bool:
    path = path or PATH
    with _LOCK:
        watches = _load(path)
        kept = [w for w in watches if w["id"] != wid]
        if len(kept) == len(watches):
            return False
        _save(path, kept)
        return True


def forget_mission(mission_id: str, *, path: Path | None = None) -> int:
    """Remove every watch of a mission (called when the mission is deleted). Returns how many were removed."""
    path = path or PATH
    with _LOCK:
        watches = _load(path)
        kept = [w for w in watches if w.get("mission_id") != mission_id]
        if len(kept) != len(watches):
            _save(path, kept)
        return len(watches) - len(kept)


def _fmt(v: float) -> str:
    return f"{v:.4g}"


def evaluate(res: dict[str, Any], args: dict[str, Any], resolve: Callable[[dict], list]) -> dict[str, Any]:
    """The state of one stored forecast now. ``resolve(args)`` returns the source run's series as [(name, array)]; it is the
    only thing read, and it is local. Returns {state, message, next_date, arrived, outside}."""
    def unavailable(reason: str) -> dict[str, Any]:
        return {"state": "unavailable", "message": reason, "next_date": None, "arrived": 0, "outside": []}

    ok, why = checkability(res)
    if not ok:
        return unavailable(f"Can't be watched: {why}.")
    if "series" in res:
        return unavailable("Can't be watched yet: a multi-series forecast is not watched.")
    if not isinstance(args.get("source"), dict):
        return unavailable("Can't be watched: it was typed in, so there is no source run to re-read.")
    try:
        named = resolve(args)
    except ValueError as exc:
        return unavailable(f"Can't be watched: the source run could not be read ({unread_words(exc)}).")
    al = aligned_actuals(res, named[0][1].tolist())
    if not al["trackable"]:
        return unavailable(f"Can't be watched: {al['reason']}.")
    h = len(al["actuals"])
    dates = res.get("future_dates") if isinstance(res.get("future_dates"), list) and len(res["future_dates"]) == h else [None] * h
    q10, q90 = res["quantiles"]["0.1"], res["quantiles"]["0.9"]
    outside = []
    for i, y in enumerate(al["actuals"]):
        if y is None or not math.isfinite(float(y)):
            continue
        if y < q10[i]:
            outside.append({"step": i + 1, "date": dates[i], "value": y, "side": "below", "by": float(q10[i]) - float(y)})
        elif y > q90[i]:
            outside.append({"step": i + 1, "date": dates[i], "value": y, "side": "above", "by": float(y) - float(q90[i])})
    arrived = al["new_steps"]
    nxt = next((i for i, y in enumerate(al["actuals"]) if y is None), None)
    next_date = dates[nxt] if nxt is not None else None
    if outside:
        o = outside[0]
        when = f" ({o['date']})" if o["date"] else ""
        more = f", and {len(outside) - 1} more" if len(outside) > 1 else ""
        msg = (f"Outside the stored 10 to 90 per cent range: step {o['step']}{when} came in {_fmt(o['by'])} {o['side']} "
               f"the range{more}.")
        return {"state": "outside", "message": msg, "next_date": next_date, "arrived": arrived, "outside": outside}
    if arrived:
        msg = f"Inside the stored 10 to 90 per cent range: {arrived} new step{'s' if arrived != 1 else ''} arrived."
        return {"state": "inside", "message": msg, "next_date": next_date, "arrived": arrived, "outside": []}
    msg = "Waiting for data" + (f". The next expected step is {next_date}." if next_date else ".")
    return {"state": "waiting", "message": msg, "next_date": next_date, "arrived": 0, "outside": []}


def evaluate_record(row: dict[str, Any], published: dict[str, float]) -> dict[str, Any]:
    """The state of a recorded forecast against the values published since, as the daily refresh last read them.

    Motivation: the source run is a saved file, so a check against it alone never sees a new figure (review, 2026-12-23).
    Logic: each forecast row is matched by its own period; a period the forecast's history already held is not news."""
    from prophet_agent.runtime import scorecard
    freq = row.get("frequency") or "monthly"
    outside, arrived, nxt = [], 0, None
    for i, r in enumerate(row.get("rows") or []):
        period = scorecard.period_of(r["date"], freq)
        if not scorecard.is_ahead(row, period, freq):
            continue
        y = published.get(period)
        if y is None:
            nxt = nxt or r["date"]
            continue
        arrived += 1
        lo, hi = float(r["q10"]), float(r["q90"])
        if y < lo or y > hi:
            outside.append({"step": i + 1, "date": r["date"], "value": y, "side": "below" if y < lo else "above",
                            "by": lo - y if y < lo else y - hi})
    if outside:
        o = outside[-1]
        more = f" {len(outside)} of the {arrived} published figures are outside." if arrived > 1 else ""
        return {"state": "outside", "next_date": nxt, "arrived": arrived, "outside": outside,
                "message": f"The figure for {o['date']} is {_fmt(o['value'])}, which is {_fmt(o['by'])} {o['side']} the range "
                           f"Prophet gave.{more}"}
    if arrived:
        return {"state": "inside", "next_date": nxt, "arrived": arrived, "outside": [],
                "message": f"{arrived} published figure{'s' if arrived != 1 else ''} so far, all inside the range Prophet gave."}
    return {"state": "waiting", "next_date": nxt, "arrived": 0, "outside": [],
            "message": "No new figure has been published yet" + (f". The next one is for {nxt}." if nxt else ".")}


def apply(watch: dict[str, Any], result: dict[str, Any], now: float) -> tuple[dict[str, Any], bool]:
    """Record a check on a watch. A notice is written only when the state changes. Returns (watch, changed)."""
    changed = result["state"] != watch.get("state")
    out = {**watch, "state": result["state"], "message": result["message"], "next_date": result["next_date"],
           "checked_at": _iso(now), "outside": result.get("outside", [])}
    if changed:
        out["notice"] = {"state": result["state"], "text": result["message"], "at": _iso(now)}
    return out, changed


def check_all(*, entry_for: Callable[[str, int], dict[str, Any] | None], mission_exists: Callable[[str], bool],
              resolve: Callable[[dict], list], now: float, path: Path | None = None,
              record_for: Callable[[str], tuple[dict, dict[str, float]] | None] = lambda _mid: None) -> list[dict[str, Any]]:
    """Check every watch once: a watch whose mission is gone is removed; the rest are evaluated and saved. Returns the watches."""
    path = path or PATH
    with _LOCK:
        watches = _load(path)
        out: list[dict[str, Any]] = []
        for w in watches:
            if not mission_exists(w.get("mission_id", "")):
                continue
            entry = entry_for(w["mission_id"], int(w["step"]))
            recorded = record_for(w["mission_id"])
            if recorded is not None:
                result = evaluate_record(*recorded)
            elif entry is None:
                result = {"state": "unavailable", "message": "Can't be watched: no stored forecast is kept at this step.",
                          "next_date": None, "arrived": 0, "outside": []}
            else:
                result = evaluate(entry["result"], entry["args"], resolve)
            updated, _ = apply(w, result, now)
            out.append(updated)
        _save(path, out)
        return out
