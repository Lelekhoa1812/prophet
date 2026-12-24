"""The forecast scorecard: every recorded forecast step is scored once its month is published, against a plain no-change guess.

Motivation: the track record scored one step and counted forecasts of the same target and month as if they were independent.
The owner asked for a scorecard that compares each forecast with "no change from the last observed value", reports how many
distinct target-months stand behind the figures next to the number of forecasts, and says "too few to judge" below a minimum.
Logic: a step is scored when its month has a published value. The first published value of a month is kept; a later revision
is noted, never scored. A step for a month already published when its forecast was made is not scored. The no-change guess is
the record's own last observed value when it stored one, else the last published value before the forecast's month. Skill is
1 - error / no-change error, aggregated as the ratio of totals (1 - sum of errors / sum of no-change errors), so one tiny
denominator cannot dominate. No Brier score is produced: the stored forecasts hold numeric centre and 10 to 90 bands only, and
no dated yes/no probability with a resolution rule (the stored shape has none). Measured figures only: nothing here is simulated.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import threading
from pathlib import Path
from typing import Any, Mapping

from prophet_agent.config import DATA
from prophet_agent.runtime import source_match as sm
from prophet_agent.runtime import track_record as tr

MIN_TARGET_MONTHS = 12                 # below this many distinct target-months a bucket is "too few to judge"
TOO_FEW = "too few to judge"
SCORED = "scored"
BUCKETS = ("0", "1-3", "4-12", "13+")
FIRST_PUBLISHED = DATA / "track_record" / "first_published.json"
SCORECARD = DATA / "track_record" / "scorecard.json"
TOL = 1e-9
_LOCK = threading.Lock()


def bucket_of(ahead: int) -> str:
    return "0" if ahead == 0 else "1-3" if ahead <= 3 else "4-12" if ahead <= 12 else "13+"


def _load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, doc: Any) -> None:
    """Write through a temporary file and an atomic rename, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def keep_first_published(observed: Mapping[str, Mapping[str, float | None]], path: Path | None = None,
                         today: str | None = None) -> dict[str, dict[str, float]]:
    """Remember the first published value of each target and month; note any later revision. Returns the values to score
    with (the first ones). A value that is missing or not finite is not stored."""
    path = path or FIRST_PUBLISHED
    seen_on = today or dt.date.today().isoformat()
    with _LOCK:
        store = _load(path, {"values": {}, "revisions": []})
        values, revisions = store["values"], store["revisions"]
        for target, months in observed.items():
            for month, raw in months.items():
                if raw is None or not math.isfinite(float(raw)):
                    continue
                v = float(raw)
                cur = values.setdefault(target, {}).get(month)
                if cur is None:
                    values[target][month] = {"value": v, "first_seen": seen_on}
                elif abs(cur["value"] - v) > TOL * max(1.0, abs(v)):
                    if not any(r["target"] == target and r["month"] == month and r["revised_value"] == v for r in revisions):
                        revisions.append({"target": target, "month": month, "first_value": cur["value"],
                                          "revised_value": v, "seen": seen_on})
        _save(path, store)
    return {t: {m: rec["value"] for m, rec in months.items()} for t, months in values.items()}


def _no_change(vals: Mapping[str, float], made_on: str, last_observed: Any, freq: str = "monthly") -> float | None:
    """The no-change guess: the value stored at the time of the forecast when there is one, else the last value published
    before the forecast's own period."""
    if isinstance(last_observed, dict) and isinstance(last_observed.get("value"), (int, float)):
        return float(last_observed["value"])
    made_i = _period_index(made_on, freq)
    prior = [p for p in vals if _period_index(p, freq) < made_i]
    return float(vals[max(prior, key=lambda p: _period_index(p, freq))]) if prior else None


def period_of(date: str, freq: str) -> str:
    return sm.period_key(dt.date.fromisoformat(str(date)[:10]), freq)


def is_ahead(record: Mapping[str, Any], period: str, freq: str) -> bool:
    """True when the period was not yet known when the forecast was made. With the last observed period stored, that decides: the
    September quarter, forecast in October before its release, is a real forecast. Without it, the forecast's own date does."""
    last = record.get("last_observed")
    if isinstance(last, dict) and last.get("period"):
        try:
            return _period_index(period, freq) > _period_index(str(last["period"]), freq)
        except ValueError:
            pass
    return _period_index(period, freq) >= _period_index(record["made_on"], freq)


def published_for(record: Mapping[str, Any], first_path: Path | None = None) -> dict[str, float]:
    """The values published for a record's target, as the scorer first saw them. Reads one file; nothing is fetched."""
    held = _load(first_path or FIRST_PUBLISHED, {"values": {}})["values"].get(record.get("target"), {})
    return {period: float(rec["value"]) for period, rec in held.items()}


def _period_index(key_or_date: str, freq: str) -> int:
    """Position of a period. A date string is first turned into its period."""
    if len(key_or_date) == 10 and key_or_date[4] == "-" and key_or_date[7] == "-":
        return sm.period_index(sm.period_key(dt.date.fromisoformat(key_or_date), freq), freq)
    return sm.period_index(key_or_date, freq)


def _interval_score(lo: float, hi: float, y: float) -> float:
    return (hi - lo) + (2 / tr.ALPHA) * (max(lo - y, 0.0) + max(y - hi, 0.0))


def _aggregate(entries: list[dict], min_target_months: int) -> dict[str, Any]:
    n = len(entries)
    months = {e["period"] for e in entries}
    pairs = [e for e in entries if e["nc_err"] is not None]
    nc_total = sum(e["nc_err"] for e in pairs)
    out: dict[str, Any] = {
        "forecasts": len({e["rec"] for e in entries}), "steps": n, "target_months": len(months),
        "coverage": round(sum(e["inside"] for e in entries) / n, 3),
        "mae": round(sum(e["err"] for e in entries) / n, 5),
        "interval_score": round(sum(e["interval"] for e in entries) / n, 5),
        "no_change_mae": round(nc_total / len(pairs), 5) if pairs else None,
        "skill": round(1 - sum(e["err"] for e in pairs) / nc_total, 4) if nc_total > 0 else None,
        "verdict": TOO_FEW if len(months) < min_target_months else SCORED,
    }
    return out


def score_records(records: list[dict], first: Mapping[str, Mapping[str, float]], *,
                  min_target_months: int = MIN_TARGET_MONTHS) -> dict[str, Any]:
    """Score every step of every record against the first published values. Returns {"targets": {...}} with, per target:
    forecasts scored, steps scored and pending, the distinct target-months, steps excluded because their month was already
    published when the forecast was made, and per months-ahead bucket the aggregates of ``_aggregate``."""
    per: dict[str, dict[str, Any]] = {}
    entries: dict[tuple[str, str], list[dict]] = {}
    for idx, r in enumerate(records):
        target, made = r.get("target"), r.get("made_on")
        if not target or not made:
            continue
        freq = r.get("frequency") or "monthly"
        t = per.setdefault(target, {"forecasts": set(), "steps_pending": 0, "excluded_published": 0})
        vals = first.get(target, {})
        nc = _no_change(vals, made, r.get("last_observed"), freq)
        rec_key = r.get("key") or f"{target}|{made}|{idx}"
        made_i = _period_index(made, freq)
        for s in r.get("rows") or []:
            period = sm.period_key(dt.date.fromisoformat(str(s["date"])[:10]), freq)
            ahead = sm.period_index(period, freq) - made_i
            if not is_ahead(r, period, freq):
                if period in vals:
                    t["excluded_published"] += 1           # published when the forecast was made: never scored
                continue
            y = vals.get(period)
            if y is None:
                t["steps_pending"] += 1                   # its period is not complete and published yet
                continue
            lo, hi, point = float(s["q10"]), float(s["q90"]), float(s["point"])
            entries.setdefault((target, bucket_of(max(0, ahead))), []).append({
                "rec": rec_key, "period": period, "err": abs(point - y), "inside": int(lo <= y <= hi),
                "interval": _interval_score(lo, hi, y), "nc_err": None if nc is None else abs(nc - y)})
            t["forecasts"].add(rec_key)
    targets: dict[str, Any] = {}
    for target, t in per.items():
        buckets = {b: _aggregate(entries[(target, b)], min_target_months) for b in BUCKETS if (target, b) in entries}
        scored_months = {m for (tg, _), es in entries.items() if tg == target for m in (e["period"] for e in es)}
        targets[target] = {"forecasts": len(t["forecasts"]), "steps_scored": sum(b["steps"] for b in buckets.values()),
                           "steps_pending": t["steps_pending"], "excluded_published": t["excluded_published"],
                           "target_months": len(scored_months), "buckets": buckets,
                           "verdict": TOO_FEW if len(scored_months) < min_target_months else SCORED}
    return {"targets": targets}


NO_SOURCE_PREFIX = "MISSION:"            # a forecast whose data source could not be proved is recorded under its own mission
NO_SOURCE = "no_source"
PLAIN_NAMES = {"VNUNEMP": "Vietnam unemployment", "AUUNEMP": "Australia unemployment", "AURATE": "Australia cash rate",
               "EPL": "Premier League", "GOLD": "Gold price", "SPX": "S&P 500", NO_SOURCE: "Other research runs"}


def _counts(records: list[dict]) -> tuple[dict[str, int], dict[str, str], dict[str, str]]:
    """How many forecasts each target has, why one cannot be scored, and its plain name. Forecasts with no source that can be
    read again are one line, not one per mission."""
    recorded: dict[str, int] = {}
    reasons: dict[str, str] = {NO_SOURCE: "Their data source could not be matched to one that can be read again."}
    names: dict[str, str] = {}
    for r in records:
        target = r.get("target")
        if not target:
            continue
        if target.startswith(NO_SOURCE_PREFIX):
            target = NO_SOURCE
        elif r.get("source_reason"):
            reasons.setdefault(target, r["source_reason"])
        recorded[target] = recorded.get(target, 0) + 1
        names[target] = PLAIN_NAMES.get(target) or r.get("target_name") or target
    return recorded, reasons, names


def run(observed: Mapping[str, Mapping[str, float]], failed: Mapping[str, str], *, record_path: Path | None = None,
        first_path: Path | None = None, out_path: Path | None = None, legacy_path: Path | None = None,
        now: str | None = None, outcomes: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Update the first-published store, score the record and write the scorecard. ``legacy_path`` also writes the older
    scores file that /api/track-record reads; it is left out when None. Paths default to the live folder: tests pass their own."""
    now = now or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    record_path = record_path or tr.PATH
    first = keep_first_published(observed, first_path, today=now[:10])
    records = tr._read(record_path)
    scored = score_records(records, first)
    recorded, reasons, names = _counts(records)
    scored["targets"] = {t: v for t, v in scored["targets"].items() if not t.startswith(NO_SOURCE_PREFIX)}
    for r in records:
        if r.get("target") in scored["targets"]:
            scored["targets"][r["target"]]["frequency"] = r.get("frequency") or "monthly"
    # A target the scorer could not observe is named with the reason: the record's own reason, else the failed fetch, else
    # that the scorer does not read its source yet. Nothing is guessed.
    not_scorable = {t: {"recorded": n, "reason": reasons.get(t) or failed.get(t) or "the scorer does not read this source yet"}
                    for t, n in recorded.items() if t not in observed}
    doc = {"outcomes": dict(outcomes or {}), "targets": scored["targets"], "names": names, "min_target_months": MIN_TARGET_MONTHS, "recorded": recorded,
           "not_scorable": not_scorable, "unscored_sources": dict(failed),
           "observed_to": {k: max(v) for k, v in observed.items() if v},
           "revisions": _load(first_path or FIRST_PUBLISHED, {"revisions": []}).get("revisions", [])[-50:],
           "scored_at": now}
    out = out_path or SCORECARD
    _save(out, doc)
    if legacy_path is not None:
        legacy = {"scores": tr.score(dict(observed), record_path), "unscored_sources": dict(failed), "scored_at": now,
                  "observed_to": {k: max(v) for k, v in observed.items() if v}}
        _save(legacy_path, legacy)
    return doc


def summary(path: Path | None = None, record_path: Path | None = None) -> dict[str, Any]:
    """The scorecard as last written, for the API. Reads files only; nothing is fetched here."""
    doc = _load(path or SCORECARD, None)
    if doc is None:
        recorded, _, names = _counts(tr._read(record_path or tr.PATH))
        from prophet_agent.runtime import outcome_record
        pending: dict[str, dict] = {}
        for r in outcome_record.read():
            t = pending.setdefault(r["league"], {"scored": 0, "pending": 0, "brier": None, "base_brier": None})
            t["pending"] += 1
        return {"scored": False, "outcomes": pending, "targets": {}, "names": names, "min_target_months": MIN_TARGET_MONTHS, "recorded": recorded, "not_scorable": {},
                "unscored_sources": {}, "observed_to": {}, "revisions": [], "scored_at": None}
    return {"scored": True, "names": {}, "outcomes": {}, **doc}
