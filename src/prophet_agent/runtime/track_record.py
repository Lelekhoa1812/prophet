"""A live track record: every delivered forecast is written down when it is made and scored when its months have passed.

Motivation vs Logic
Motivation (Mission 11): the panel's accuracy claims came from backtests on history the models could be tuned against. The only
out-of-sample evidence is what the system delivered and what then happened. Logic: when a mission ends with a delivered forecast
(``prediction_quality.delivered_rows``: the scenario-weighted table, else the pack's), one row per (target, day, centre) is appended to
``data/track_record/forecasts.jsonl``: the dates, centre, 10th and 90th percentiles of every step, and the unadjusted pack's own
when a scenario changed it. ``score`` compares each step whose date has an observation: absolute error of the centre, whether the
outcome fell inside the 10-90 range, and the interval score (width plus 20 times the miss outside, the 80 per cent form). It
returns per-target summaries by months ahead. Nothing here changes a forecast; it records and measures them.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from prophet_agent.config import DATA
from prophet_agent.runtime import prediction_quality as pq

PATH = DATA / "track_record" / "forecasts.jsonl"
SCORES = DATA / "track_record" / "scores.json"     # written by scripts/score_track_record.py
ALPHA = 0.2            # the 10-90 range is an 80 per cent interval; the interval score penalises a miss by 2 / ALPHA


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _base_rows(history: list[dict]) -> list[dict] | None:
    """The unadjusted pack's rows when a scenario forecast changed the delivered ones."""
    sc = None
    for h in reversed(history):
        if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == "scenario_forecast" and "error" not in h:
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            if isinstance(full, dict) and isinstance(full.get("pack"), str):
                sc = full
                break
    if not sc:
        return None
    try:
        from prophet_agent.tools.fundamentals_tool import _pack_input
        d = _pack_input(sc["pack"])
        dates = d.get("future_dates") or []
        if len(dates) != len(d["point"]):
            return None
        return [{"date": str(t)[:10], "point": float(p), "q10": float(a), "q90": float(b)}
                for t, p, a, b in zip(dates, d["point"], d["q10"], d["q90"])]
    except Exception:                  # noqa: BLE001 - an unreadable pack leaves the base out
        return None


def record(history: list[dict], target: str, today: str, path: Path | None = None) -> dict | None:
    """Append the mission's delivered forecast once (same target, day and centre path); the row, or None."""
    rows = pq.delivered_rows(history)
    if not rows or not target or any(not r["date"] for r in rows):
        return None
    path = path or PATH
    key = f"{target}|{today}|{rows[0]['date']}|{rows[-1]['date']}|{round(rows[-1]['point'], 4)}"
    if any(r.get("key") == key for r in _read(path)):
        return None
    row = {"key": key, "target": target, "made_on": today, "rows": rows, "base_rows": _base_rows(history)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    return row


OPEN_DATA = "download_open_data"
FORECAST_TOOLS = ("forecast_report", "scenario_forecast", "timesfm_forecast")
DATASETS_ROOT = DATA / "datasets"
_TRANSFORM_WORDS = {"raw": "", "month_last": " (last observation of each month)", "yoy_pct": " (year on year, %)"}


def target_id(desc: dict) -> str:
    """The grouping key of a re-fetchable series: the same source, parameters, column and transformation are one target."""
    return f"{desc['source']}|{json.dumps(desc['params'], sort_keys=True)}|{desc['column']}|{desc['transform']}"


def target_name(desc: dict) -> str:
    """A readable name: the source's title and the column, never a mission id."""
    return f"{desc['title']}: {desc['column']}{_TRANSFORM_WORDS.get(desc['transform'], '')}"


def _history_of(history: list[dict]) -> tuple[list[float] | None, str | None]:
    """The values of the delivered forecast's own history, read from its source run (the newest forecast that names one)."""
    from prophet_agent.tools.series_io import resolve_series
    args = None
    for h in reversed(history):
        if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") in FORECAST_TOOLS and "error" not in h:
            a = h.get("args") if isinstance(h.get("args"), dict) else {}
            if isinstance(a.get("source"), dict):
                args = a
                break
    if args is None:
        return None, "the forecast names no source run, so its history cannot be compared with the downloads"
    try:
        named = resolve_series(args)
    except ValueError as exc:
        return None, f"the forecast's source run could not be read ({str(exc)[:120]})"
    if len(named) != 1:
        return None, "a multi-series forecast is not matched to one download"
    return [float(x) for x in named[0][1].tolist()], None


def source_of(history: list[dict], datasets_root: Path | None = None) -> tuple[dict | None, str | None]:
    """Which download a mission's delivered forecast came from, proved by its numbers: (descriptor, None), or (None, reason).

    Motivation: a forecast is worth scoring only if its figures can be read again once the real figure is published, and most
    research missions download several files. Logic: the forecast's own history is compared with each downloaded table (see
    runtime.source_match): one column reproduces it, raw, as a month's last observation, or as year-on-year change recomputed
    from the level. Two or more different columns reproducing it equally is ambiguous and the reason says so. The descriptor
    stores the source key and parameters (which build the address through the project's source table), the column, the
    transformation, the frequency and the last observed value and date. Nothing is guessed.
    """
    from prophet_agent.opendata import sources
    from prophet_agent.runtime import source_match
    hist, why = _history_of(history)
    if hist is None:
        return None, why
    root = datasets_root or DATASETS_ROOT
    cands, unreadable = [], 0
    for h in history:
        if not (isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == OPEN_DATA and "error" not in h):
            continue
        res = h.get("result") if isinstance(h.get("result"), dict) else {}
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        key = res.get("source") or args.get("source")
        params = args.get("params") if isinstance(args.get("params"), dict) else {}
        path = root / str(res.get("dataset_id") or "x") / str(res.get("name") or "x")
        table = source_match.parse_table(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else None
        if table is None or not isinstance(key, str):
            unreadable += 1
            continue
        cands.append({"key": key, "params": params, "name": res.get("name"), "table": table})
    if not cands:
        if unreadable:
            return None, f"{unreadable} open-data download(s) stored without a readable table, so the source is not proved"
        return None, "no open-data download in this mission, so the series has no re-fetchable source"
    res = source_match.match(hist, cands)
    if res["match"] is None:
        return None, res["reason"]
    m = res["match"]
    try:
        url = sources.build_url(m["candidate"]["key"], m["candidate"]["params"])
    except ValueError as exc:
        return None, f"the source cannot be re-fetched with the recorded parameters: {str(exc)[:160]}"
    desc = {"kind": "open_data", "source": m["candidate"]["key"], "params": m["candidate"]["params"], "url": url,
            "column": m["column"], "transform": m["transform"], "frequency": m["frequency"],
            "title": sources.get(m["candidate"]["key"]).title,
            "last_observed": {"period": m["period"], "date": m["date"], "value": m["value"]}}
    desc["target"] = target_id(desc)
    desc["target_name"] = target_name(desc)
    return desc, None


def record_mission(history: list[dict], *, mission_id: str, today: str, target: str | None = None,
                   path: Path | None = None, datasets_root: Path | None = None) -> dict | None:
    """Append any mission's delivered single-series forecast once, with its source (or why there is none); the row, or None.

    Motivation: only missions with a known target were recorded, so 1,164 forecasts covered five targets. Logic: every
    mission with a delivered table is recorded. Its row names the source when it can be re-fetched (see source_of) and the
    reason when it cannot, the unit when the download states one, and the steps already published when the forecast was
    made. Rows written by record() before this stay valid; they carry no source fields.
    """
    rows = pq.delivered_rows(history)
    if not rows or any(not r["date"] for r in rows):
        return None
    path = path or PATH
    label = target or f"MISSION:{mission_id}"
    key = f"{label}|{mission_id}|{today}|{rows[0]['date']}|{rows[-1]['date']}|{round(rows[-1]['point'], 4)}"
    if any(r.get("key") == key for r in _read(path)):
        return None
    source, reason = source_of(history, datasets_root)
    frequency = source["frequency"] if source else None
    if source and (target is None or frequency != "monthly"):     # the panel's own readers are monthly
        label = source["target"]
    unit = None
    for h in history:
        if isinstance(h, dict) and h.get("tool") == OPEN_DATA and "error" not in h and isinstance(h.get("result"), dict):
            unit = h["result"].get("unit") if isinstance(h["result"].get("unit"), str) else unit
    row = {"key": key, "target": label, "mission_id": mission_id, "made_on": today, "rows": rows,
           "base_rows": _base_rows(history), "source": source, "source_reason": reason, "unit": unit,
           "frequency": frequency or "monthly", "target_name": source["target_name"] if source else label,
           "last_observed": source["last_observed"] if source else None,
           "published_at_made": sorted({r["date"] for r in rows if _months_between(today, r["date"]) < 0})}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def _months_between(a: str, b: str) -> int:
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])


def _interval_score(lo: float, hi: float, y: float) -> float:
    return (hi - lo) + (2 / ALPHA) * (max(lo - y, 0.0) + max(y - hi, 0.0))


def score(observed: dict[str, dict[str, float]], path: Path | None = None) -> dict[str, Any]:
    """Per target: the steps with an observation, the share inside the 10-90 range, the mean absolute error of the centre and
    of the unadjusted centre (where recorded), by months ahead (0 for the month it was made in, 1-3, 4-12, 13+). A step for a
    month before the one the forecast was made in is not scored (its value was already out); ``excluded_published`` counts
    them. ``observed`` is {target: {YYYY-MM: value}}.
    Rows made on one day for one target count once per step date (the newest made_on wins)."""
    latest: dict[tuple[str, str], tuple[str, dict, dict | None]] = {}
    published: set[tuple[str, str]] = set()
    for r in sorted(_read(path or PATH), key=lambda r: r["made_on"]):
        base = {b["date"]: b for b in r.get("base_rows") or []}
        for s in r["rows"]:
            if _months_between(r["made_on"], s["date"]) < 0:
                # Gap analysis 2026-12-11: a pack whose data ended in February "forecast" March to October on 30 November,
                # when those months were already published; all nine of the first scored steps were such. Not out of
                # sample: not scored, and counted. The newest forecast made before a month counts for it, not a later one.
                published.add((r["target"], s["date"]))
                continue
            latest[(r["target"], s["date"])] = (r["made_on"], s, base.get(s["date"]))
    out: dict[str, Any] = {}
    for target, date in published - set(latest):
        if (observed.get(target) or {}).get(date[:7]) is not None:
            out.setdefault(target, {}).setdefault("excluded_published", 0)
            out[target]["excluded_published"] += 1
    for (target, date), (made, s, b) in latest.items():
        y = (observed.get(target) or {}).get(date[:7])
        if y is None:
            continue
        ahead = _months_between(made, date)
        bucket = "0" if ahead == 0 else "1-3" if ahead <= 3 else "4-12" if ahead <= 12 else "13+"
        t = out.setdefault(target, {}).setdefault(bucket, {"n": 0, "inside": 0, "abs_err": 0.0, "interval_score": 0.0,
                                                           "base_n": 0, "base_abs_err": 0.0})
        t["n"] += 1
        t["inside"] += int(s["q10"] <= y <= s["q90"])
        t["abs_err"] += abs(s["point"] - y)
        t["interval_score"] += _interval_score(s["q10"], s["q90"], y)
        if b:
            t["base_n"] += 1
            t["base_abs_err"] += abs(b["point"] - y)
    for buckets in out.values():
        for t in buckets.values():
            if not isinstance(t, dict):
                continue
            n = t["n"]
            t.update({"coverage": round(t["inside"] / n, 3), "mae": round(t["abs_err"] / n, 5),
                      "interval_score": round(t["interval_score"] / n, 5),
                      "base_mae": round(t["base_abs_err"] / t["base_n"], 5) if t["base_n"] else None})
            for k in ("inside", "abs_err", "base_abs_err"):
                t.pop(k)
    return out


def summary(scores_path: Path | None = None, path: Path | None = None) -> dict[str, Any]:
    """What the record holds now, for the API: forecasts recorded per target, and the latest scores with when they were
    made. Reads files only; scoring needs the network and runs in scripts/score_track_record.py."""
    recorded: dict[str, int] = {}
    first = None
    for r in _read(path or PATH):
        recorded[r["target"]] = recorded.get(r["target"], 0) + 1
        first = min(first or r["made_on"], r["made_on"])
    sp = scores_path or SCORES
    scored = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else None
    return {"recorded": recorded, "recorded_since": first, "scores": (scored or {}).get("scores") or {},
            "observed_to": (scored or {}).get("observed_to") or {}, "unscored_sources": (scored or {}).get("unscored_sources") or {},
            "scored_at": (scored or {}).get("scored_at"), "scored": scored is not None}
