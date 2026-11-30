"""Versioned dated event calendar: central-bank meetings, releases, budgets, elections, trade deadlines, football windows.

Motivation vs Logic
Motivation (Mission 11, owner decision 2026-11-30): political and policy events are not a structured input; missions
searched for them each run and nothing was kept. Logic: one immutable JSON snapshot (calendar.json) holds events, each with a
date, a kind, an area, the targets it bears on and at least one source with the date it was read and how (fetched, snippet or
not verified). ``validate`` rejects an event with no source, an occurred event with no outcome date, a snippet read dated
'official', and a branch-opening event without a labelled probability. ``upcoming`` lists the next months of events for a
target. Probabilities are labelled model, market, judgement or none; none means the calendar does not know one.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

PATH = Path(__file__).with_name("calendar.json")
TARGETS = ("VNUNEMP", "AUUNEMP", "AURATE", "EPL", "GOLD", "SPX")
KINDS = {"monetary_decision", "monetary_publication", "fiscal_budget", "fiscal_update", "election", "party_congress",
         "legislature_session", "trade_deadline", "tariff_action", "sanctions", "geopolitical", "opec_meeting",
         "statistical_release", "football_window", "football_fixture_release", "football_rule_change", "international_break"}
AREAS = {"monetary_au", "monetary_us", "labour_au", "labour_vn", "fiscal_au", "politics_vn", "politics_us", "trade_us_cn",
         "energy_opec", "geopolitics", "football_eng"}
STATUSES = {"scheduled", "occurred", "postponed", "cancelled", "unknown"}
CONFIDENCE = {"official", "media", "third_party", "estimated"}
METHODS = {"fetched", "snippet", "not_verified"}
PROB_SOURCES = {"model", "market", "judgement", "none"}
DOMAIN_TARGET = {("policy_rate", "Australia"): "AURATE", ("labour_market", "Australia"): "AUUNEMP",
                 ("labour_market", "Vietnam"): "VNUNEMP", ("sports_league", None): "EPL", ("precious_metal", None): "GOLD",
                 ("equity_index", None): "SPX"}


def load(path: Path | None = None) -> dict[str, Any]:
    doc = json.loads((path or PATH).read_text(encoding="utf-8"))
    problems = validate(doc)
    if problems:
        raise ValueError("the event calendar is invalid: " + "; ".join(problems[:5]))
    return doc


def validate(doc: dict[str, Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for e in doc.get("events") or []:
        eid = str(e.get("event_id") or "")
        tag = eid or "(no id)"
        if not eid or eid in seen:
            out.append(f"{tag}: event_id missing or repeated")
        seen.add(eid)
        try:
            start = date.fromisoformat(str(e.get("start")))
            end = date.fromisoformat(str(e.get("end") or e.get("start")))
            if end < start:
                out.append(f"{tag}: end before start")
        except ValueError:
            out.append(f"{tag}: start/end must be ISO dates")
        if e.get("kind") not in KINDS:
            out.append(f"{tag}: unknown kind {e.get('kind')!r}")
        if e.get("area") not in AREAS:
            out.append(f"{tag}: unknown area {e.get('area')!r}")
        if e.get("status") not in STATUSES:
            out.append(f"{tag}: unknown status {e.get('status')!r}")
        if e.get("date_confidence") not in CONFIDENCE:
            out.append(f"{tag}: unknown date_confidence {e.get('date_confidence')!r}")
        if not e.get("targets") or not set(e["targets"]) <= set(TARGETS):
            out.append(f"{tag}: targets must be a non-empty subset of {TARGETS}")
        if e.get("time_local") and not e.get("tz"):
            out.append(f"{tag}: time_local needs tz")
        srcs = e.get("sources") or []
        if not srcs:
            out.append(f"{tag}: no source")
        for s in srcs:
            if not s.get("url") or not s.get("read_date") or s.get("method") not in METHODS:
                out.append(f"{tag}: a source needs url, read_date and method in {sorted(METHODS)}")
        if e.get("date_confidence") == "official" and srcs and all(s.get("method") != "fetched" for s in srcs):
            out.append(f"{tag}: 'official' needs a source that was fetched, not a snippet")
        if e.get("status") == "occurred" and not (e.get("outcome") or {}).get("observed_on"):
            out.append(f"{tag}: occurred needs outcome.observed_on")
        if e.get("status") == "postponed" and not e.get("postponed_from"):
            out.append(f"{tag}: postponed needs postponed_from")
        sc = e.get("scenario") or {}
        if sc.get("opens_branch"):
            pr = sc.get("probability") or {}
            if pr.get("source") not in PROB_SOURCES or not sc.get("branch_id"):
                out.append(f"{tag}: a branch needs branch_id and a probability labelled {sorted(PROB_SOURCES)}")
            if pr.get("source") == "none" and pr.get("value") is not None:
                out.append(f"{tag}: probability source 'none' cannot carry a value")
    return out


def target_of(domain: str, place: str | None) -> str | None:
    return DOMAIN_TARGET.get((domain, place)) or DOMAIN_TARGET.get((domain, None))


def upcoming(target: str, as_of: date, months: int = 12, doc: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Events for a target from ``as_of`` to ``months`` later, earliest first (a window that has started and not ended counts)."""
    if target not in TARGETS:
        raise ValueError(f"unknown target {target!r}; known: {TARGETS}")
    doc = doc or load()
    horizon = as_of + timedelta(days=round(months * 30.44))
    rows = []
    for e in doc["events"]:
        if target not in e["targets"] or e["status"] == "cancelled":
            continue
        start = date.fromisoformat(e["start"])
        end = date.fromisoformat(e.get("end") or e["start"])
        if end >= as_of and start <= horizon:
            rows.append(e)
    return sorted(rows, key=lambda e: (e["start"], e["event_id"]))


def recent(target: str, as_of: date, months: int = 6, doc: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Events for a target that happened in the ``months`` before ``as_of`` (status occurred), latest first."""
    doc = doc or load()
    since = as_of - timedelta(days=round(months * 30.44))
    rows = [e for e in doc["events"] if target in e["targets"] and e["status"] == "occurred"
            and since <= date.fromisoformat(e["start"]) <= as_of]
    return sorted(rows, key=lambda e: e["start"], reverse=True)
