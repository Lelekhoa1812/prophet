"""A live record of match-probability forecasts, scored with the Brier score once each match is played.

Motivation vs Logic
Motivation: the track record scored only number forecasts, so a delivered league simulation left nothing that could be checked
against what happened. Logic: when a mission ends, the upcoming matches of its latest season simulation (home, draw and away
probabilities) are appended once per match to ``data/track_record/outcomes.jsonl``, with the league's home/draw/away frequency
of the matches the ratings were fitted on as the no-skill comparison. ``score`` reads each league's published results file again
and gives, per league, the mean Brier score of the forecasts and of that frequency (0 is perfect, 2 is certain and wrong). The
first forecast of a match is the one kept, so a later, better-informed one does not replace it. Nothing here changes a forecast.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Callable

from prophet_agent.config import DATA

PATH = DATA / "track_record" / "outcomes.jsonl"
TOOL = "simulate_season"


def read(path: Path | None = None) -> list[dict]:
    path = path or PATH
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _results_url(league: str, date: str) -> str:
    from prophet_agent.tools.league_backtest_tool import BASE, season_code
    year, month = int(date[:4]), int(date[5:7])
    return BASE.format(code=season_code(year if month >= 7 else year - 1), league=league)


def record(history: list[dict], today: str, path: Path | None = None) -> int:
    """Append the upcoming matches of the newest simulation that names its league; how many were new."""
    for h in reversed(history):
        if not (isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == TOOL and "error" not in h):
            continue
        sim = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
        league = ((sim or {}).get("auto_history") or {}).get("league")
        if league and sim.get("next_matches") and sim.get("base_rates"):
            break
    else:
        return 0
    path = path or PATH
    seen = {r["key"] for r in read(path)}
    rows = []
    for m in sim["next_matches"]:
        date = str(m.get("date") or "")[:10]
        key = f"{league}|{date}|{m['home']}|{m['away']}"
        if date > today and key not in seen:
            rows.append({"key": key, "league": league, "made_on": today, "date": date, "home": m["home"], "away": m["away"],
                         "p": m["p"], "base": sim["base_rates"], "results_url": _results_url(league, date)})
    if rows:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    return len(rows)


def _brier(p: list[float], outcome: int) -> float:
    return sum((v - (i == outcome)) ** 2 for i, v in enumerate(p))


def score(records: list[dict], fetch: Callable[[str], bytes], deadline: float | None = None,
          clock: Callable[[], float] | None = None) -> dict[str, dict[str, Any]]:
    """Per league: matches scored and still to play, the mean Brier score and the base rate's. A file that cannot be read, or a
    time limit, leaves its matches pending."""
    from prophet_agent.forecast.sports import club_key, parse_matches
    results: dict[str, dict] = {}
    for url in sorted({r["results_url"] for r in records}):
        if deadline is not None and clock is not None and clock() >= deadline:
            break
        try:
            played = parse_matches(fetch(url).decode("utf-8-sig", errors="replace"), url.rsplit("/", 1)[-1])
        except Exception:                    # noqa: BLE001 - its matches stay pending until a later day
            continue
        results[url] = {(str(m.date)[:10], club_key(m.home), club_key(m.away)): m for m in played if m.played}
    out: dict[str, dict[str, Any]] = {}
    for r in records:
        t = out.setdefault(r["league"], {"scored": 0, "pending": 0, "brier": 0.0, "base_brier": 0.0})
        m = _find(results.get(r["results_url"], {}), r)
        if m is None:
            t["pending"] += 1
            continue
        outcome = 0 if m.home_goals > m.away_goals else 1 if m.home_goals == m.away_goals else 2
        t["scored"] += 1
        t["brier"] += _brier(r["p"], outcome)
        t["base_brier"] += _brier(r["base"], outcome)
    for t in out.values():
        for k in ("brier", "base_brier"):
            t[k] = t[k] / t["scored"] if t["scored"] else None
    return out


def _find(played: dict, r: dict):
    """The result of one recorded match: the same clubs within three days of the date (a match can be moved)."""
    from prophet_agent.forecast.sports import club_key
    home, away, day = club_key(r["home"]), club_key(r["away"]), dt.date.fromisoformat(r["date"])
    for off in (0, 1, -1, 2, -2, 3, -3):
        m = played.get(((day + dt.timedelta(days=off)).isoformat(), home, away))
        if m is not None:
            return m
    return None
