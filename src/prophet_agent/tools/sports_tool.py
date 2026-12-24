"""simulate_season: fit a sports model on a results file and simulate the rest of the season.

Motivation vs Logic
Motivation: a planner asked for a league table forecast summed points ranges across teams, which is meaningless, and had no
model of a season. The tool gives each team its own range and probabilities, with the backtest beside them.
Logic: the results come from one of the person's uploaded files or an analysis run's out/ file, read only. A CSV or an
openfootball football.json is parsed by forecast.sports. The full result is kept in the ledger; the planner sees a compact view.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from prophet_agent.forecast.sports import (DEFAULT_HALF_LIFE_DAYS, DEFAULT_POINTS, DEFAULT_PRIOR_SD, FOOTBALL, WIN_LOSS,
                                           compare_outright, parse_matches, placeholder_rows, simulate_season)
from prophet_agent.runtime.runner import Tool
from prophet_agent.tools.series_io import RUN_ID, run_id_refusal, source_path

MAX_SIMS = 100_000
ALLOWED = {"sport", "results", "history", "source", "fixtures", "teams", "simulations", "seed", "points", "half_life_days",
           "prior_sd", "relegation_places", "top_places", "playoff_places", "games_per_team", "backtest", "xg_weight",
           "adjustments", "outright", "outright_source",
           "market_weight", "availability", "band_expansion_points"}


# A football-data.co.uk season file. Every season of a league lands under the same name (E0.csv), so a mission cannot hold
# three of them as files; round 20261128-173823 (EPL) never fitted on earlier seasons for that reason and finished on a
# simulation without this season's results. The tool reads such a URL itself, as league_backtest does.
FOOTBALL_DATA = re.compile(r"^https://(?:www\.)?football-data\.co\.uk/mmz4281/(\d{4})/([A-Z0-9]+)\.csv$")


def _fetch(url: str) -> bytes:
    from prophet_agent.opendata import market
    return market._get(url, timeout_s=market.DEFAULT_TIMEOUT_S, resolver=None)[0]


def _named_text(name: Any, datasets: dict[str, Path], label: str) -> tuple[str, str]:
    """The text of a mission file name, a sandbox run's out/ file ({run_id, file}) or a football-data.co.uk season URL."""
    if isinstance(name, dict):
        if not RUN_ID.match(str(name.get("run_id", ""))):
            # Round 20261207-100906 (EPL, mission c598d2d2): {"file": "in/epl-2026-GMTStandardTime.csv", "run_id": "2"} and {"file":
            # "https://football-data.co.uk/mmz4281/2526/E0.csv"} were refused five times. Neither names a run: the first is a file
            # the mission holds, the second a season address. Each is read as what it names; anything else is refused with the form.
            named = name.get("file")
            if isinstance(named, str) and (FOOTBALL_DATA.match(named.strip()) or re.sub(r"^(?:\./)?(?:in/)?", "", named.strip()) in datasets):
                return _named_text(named, datasets, label)
            raise ValueError(run_id_refusal(name, label) + (f". The mission's own files are {sorted(datasets)}" if datasets else ""))
        path = source_path({"source": name})
        return path.read_text(encoding="utf-8"), path.name
    if isinstance(name, str) and (m := FOOTBALL_DATA.match(name.strip())):
        url = f"https://football-data.co.uk/mmz4281/{m.group(1)}/{m.group(2)}.csv"
        return _fetch(url).decode("utf-8-sig", errors="replace"), f"{m.group(2)}_{m.group(1)}.csv"
    if isinstance(name, str) and name not in datasets:
        # Round 20261201-113319 (EPL): "in/epl-2026-GMTStandardTime.csv", the path a sandbox cell reads the file at, was
        # refused three times and the mission stalled. A mission file named with its sandbox folder is that file.
        bare = re.sub(r"^(?:\./)?(?:in/)?", "", name.strip())
        if bare in datasets:
            name = bare
    if not isinstance(name, str) or name not in datasets:
        raise ValueError(f"{label} must be one of the mission's file names {sorted(datasets)}, a football-data.co.uk "
                         "season URL (https://football-data.co.uk/mmz4281/2526/E0.csv), or {run_id, file} of a file a "
                         "sandbox run wrote")
    return Path(datasets[name]).read_text(encoding="utf-8"), name


def _int(args: dict, key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"{key} must be a whole number from {low} to {high}")
    return value


def _adjustments(raw: Any) -> list[dict]:
    """Checked club adjustments: {team, shift (log goals, -0.5 to 0.5), until (optional date), reason, evidence}."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 20:
        raise ValueError("adjustments must be a list of at most 20 {team, shift, until, reason, evidence}")
    out = []
    for i, a in enumerate(raw, start=1):
        if not isinstance(a, dict) or not isinstance(a.get("team"), str) or not a["team"].strip():
            raise ValueError(f"adjustment {i} needs a team")
        v = a.get("shift")
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not -0.5 <= v <= 0.5:
            raise ValueError(f"adjustment {i}: shift is in log goals from -0.5 to 0.5 (-0.1: about 10% fewer goals scored "
                             "and 10% more conceded)")
        reason, evidence = str(a.get("reason") or "").strip(), str(a.get("evidence") or "").strip()
        if not reason or len(evidence) < 6:
            raise ValueError(f"adjustment {i}: give the reason (injuries, a manager change, European fixtures) and the "
                             "evidence (the URL or file it came from)")
        until = a.get("until")
        if until is not None and not (isinstance(until, str) and len(until) >= 10 and until[4] == "-"):
            raise ValueError(f"adjustment {i}: until is a date (YYYY-MM-DD) or left out")
        out.append({"team": a["team"].strip(), "shift": float(v), "until": until[:10] if until else None,
                    "reason": reason[:200], "evidence": evidence[:300]})
    return out


def _auto_availability(matches: list, fixtures: list | None, given: list[dict], fetch, today=None) -> tuple[list[dict], dict]:
    """Club adjustments for the injuries, doubts and suspensions the Fantasy Premier League's public data lists today.

    Motivation (round 20261204-123516, EPL): the answer said "No explicit adjustment for European congestion or key injuries was
    made", and the research lanes had found no structured injury data for any of the 20 clubs. Logic (forecast/availability.py):
    only for a football season under way (a match played in the last 60 days and matches still to play) whose clubs the source
    holds (60 % or more); a club the call already adjusted keeps the call's adjustment; each other club whose players out or doubtful
    carry enough of its season points takes a bounded, time-limited shift. The statuses and shares are read; the size of the shift is
    an assumption the result names. Unchanged, with the reason, when the file cannot be read."""
    from datetime import date, datetime
    from prophet_agent.forecast import availability as av
    from prophet_agent.forecast.sports import club_key
    today = today or date.today()
    games = list(matches) + list(fixtures or [])
    played = sorted(str(m.date)[:10] for m in matches if m.played and m.date)
    if not played or not (fixtures or any(not m.played for m in games)):        # nothing played, or nothing left to play
        return [], {}
    try:
        if (today - datetime.strptime(played[-1], "%Y-%m-%d").date()).days > av.RECENT_DAYS:
            return [], {}                                    # a season that is not under way: today's statuses say nothing about it
    except ValueError:
        return [], {}
    teams = sorted({m.home for m in games} | {m.away for m in games})
    try:
        data = av.parse(fetch(av.URL))
    except Exception as exc:                                 # noqa: BLE001 - the simulation stands without the signal
        return [], {"source": av.URL, "error": str(exc)[:120]}
    by_key = {club_key(t): t for t in teams}
    rows = [{**r, "team": by_key[club_key(r["team"])]} for r in av.club_availability(data) if club_key(r["team"]) in by_key]
    if len(rows) < av.OVERLAP * len(teams):
        return [], {}                                        # another league than the source's
    taken = {club_key(a["team"]) for a in given}
    rows = [r for r in rows if club_key(r["team"]) not in taken]
    current = next((str(e.get("name")) for e in data.get("events") or [] if isinstance(e, dict) and e.get("is_current")), "")
    adj = av.adjustments(rows, today, current)
    applied = {a["team"] for a in adj}
    info = {"source": av.URL, "gameweek": current, "read_on": today.isoformat(), "applied": len(adj),
            "clubs": [{k: r[k] for k in ("team", "n_out", "loss_share", "shift", "players")} for r in rows if r["team"] in applied][:20],
            "assumption": (f"the statuses, chances and points shares are read from the source; the size of the shift "
                           f"(-{av.ELASTICITY} x share, cap {av.CAP} log goals, lasting {av.HORIZON_DAYS} days) is an assumption, "
                           "not fitted: no history of statuses was available")}
    if adj:
        info["note"] = (f"{len(adj)} clubs took a bounded shift for players out or doubtful, read from {av.URL} on "
                        f"{today.isoformat()} ({current or 'current round'}); the largest is "
                        f"{min(a['shift'] for a in adj):+.3f} log goals for {min(adj, key=lambda a: a['shift'])['team']}")
    return adj, info


AUTO_HISTORY_SEASONS = 2
AUTO_LEAGUES = ("E0", "E1", "SP1", "D1", "I1", "F1", "SC0", "N1")    # football-data.co.uk codes, tried in this order
AUTO_OVERLAP = 0.6       # share of this season's clubs the previous season must hold for the league to be the same one


def _auto_history(matches: list, fixtures: list | None, fetch) -> tuple[list | None, dict]:
    """Earlier seasons of the same league from football-data.co.uk, when the call named none.

    Motivation (round 20261129-150148, EPL): the planner passed no history, so the ratings were fitted on this season's 110
    matches alone ("history_matches": 0). Measured on the eight EPL seasons 2018/19 to 2025/26 (forecast.sports, season
    backtest): with two earlier seasons the rating model's final-points MAE was 6.53 after matchday 12 against 7.49 on this
    season's goals alone, and 4.67 against 5.46 after matchday 19.
    Logic: the season starts in the year of the first dated match (the year before for a date before July). For each
    football-data.co.uk league in turn, the previous season is fetched; the first whose clubs, mapped to this season's
    spelling, include AUTO_OVERLAP of this season's clubs is the league, and the season before it is fetched too. Nothing
    when no league matches or the files cannot be read; the result says which seasons were used."""
    from prophet_agent.forecast.sports import _same_names
    from prophet_agent.tools.league_backtest_tool import BASE, season_code
    games = list(matches) + list(fixtures or [])
    dated = sorted(str(m.date)[:10] for m in games if m.date)
    teams = sorted({m.home for m in games} | {m.away for m in games})
    if not dated or len(teams) < 10:
        return None, {}
    year, month = int(dated[0][:4]), int(dated[0][5:7])
    start = year if month >= 7 else year - 1
    tried = []
    for league in AUTO_LEAGUES:
        url = BASE.format(code=season_code(start - 1), league=league)
        try:
            prev = parse_matches(fetch(url).decode("utf-8-sig", errors="replace"), f"{league}_{season_code(start - 1)}.csv")
        except Exception as exc:                     # noqa: BLE001 - one unreadable file never stops the simulation
            tried.append(f"{league}: {str(exc)[:80]}")
            continue
        mapped, _ = _same_names(prev, teams)
        seen = {m.home for m in mapped} | {m.away for m in mapped}
        if len(seen & set(teams)) < AUTO_OVERLAP * len(teams):
            tried.append(f"{league}: {len(seen & set(teams))} of {len(teams)} clubs")
            continue
        history, urls = list(prev), [url]
        for back in range(2, AUTO_HISTORY_SEASONS + 1):
            older = BASE.format(code=season_code(start - back), league=league)
            try:
                history.extend(parse_matches(fetch(older).decode("utf-8-sig", errors="replace"),
                                             f"{league}_{season_code(start - back)}.csv"))
                urls.append(older)
            except Exception:                        # noqa: BLE001
                break
        return history, {"league": league, "sources": urls, "matches": len(history),
                         "note": (f"no earlier seasons were named, so {len(urls)} earlier season(s) of league {league} were "
                                  f"read from football-data.co.uk ({', '.join(urls)}) and fitted the ratings as history")}
    return None, {"tried": tried[:4]}


def _season_start(matches: list, fixtures: list | None) -> int | None:
    dated = sorted(str(m.date)[:10] for m in list(matches) + list(fixtures or []) if m.date)
    if not dated:
        return None
    year, month = int(dated[0][:4]), int(dated[0][5:7])
    return year if month >= 7 else year - 1


def _complete_history(matches: list, fixtures: list | None, history: list, fetch) -> tuple[list, dict]:
    """The named history, with the season just before this one added when the call left it out, and the league found so
    this season's xG and closing prices are attached as with an automatic history.

    Motivation (round 20261129-203444, EPL): the planner named 2022/23 to 2024/25 as history for the 2026/27 season, so the
    ratings never saw 2025/26, the newest complete season, and the call, having named its history, also got no xG or prices
    (those were attached only to an automatic history). Logic: _auto_history finds the league and reads the previous
    season; when no named match falls in that season (July to June), its matches are put first in the history. The result
    says what was added."""
    start = _season_start(matches, fixtures)
    if start is None:
        return history, {}
    found, info = _auto_history(matches, fixtures, fetch)
    if not info.get("league"):
        return history, {}
    lo, hi = f"{start - 1}-07-01", f"{start}-06-30"
    has_prev = any(m.date and lo <= str(m.date)[:10] <= hi for m in history)
    out = dict(info)
    if has_prev or not found:
        out.pop("note", None)
        return history, {"league": info["league"], "sources": [], "matches": len(history)}
    prev = [m for m in found if m.date and lo <= str(m.date)[:10] <= hi]
    out.update(matches=len(prev) + len(history), sources=info["sources"][:1],
               note=(f"the history named left out {start - 1}/{str(start)[2:]}, the season just before this one, so it was "
                     f"read from football-data.co.uk ({info['sources'][0]}) and added to the named seasons "
                     f"({len(prev)} matches)"))
    return prev + list(history), out


def _auto_signals(matches: list, fixtures: list | None, league: str, fetch) -> tuple[list, dict]:
    """This season's played matches with the expected goals and closing prices of football-data.co.uk's file for the season.

    Motivation (round 20261129-163137, EPL): the results came from a fixtures site, which carries scores only, so the
    ratings saw no xG and no bookmaker prices although football-data.co.uk's 2026/27 file held both for all 110 matches
    (HxG, AxG, closing averages). Logic: only when no played match carries xG or prices and the league is known (from the
    earlier seasons read for history). The season's file is fetched, its clubs mapped to this season's spelling, and each
    played match takes the signals of the same home and away clubs' match there; scores stay those of the results file.
    Unchanged, with the reason, when the file cannot be read or matches under half the played games."""
    from dataclasses import replace
    from prophet_agent.forecast.sports import _same_names
    from prophet_agent.tools.league_backtest_tool import BASE, season_code
    played = [m for m in matches if m.played]
    if not played or any(m.xg or m.market for m in played):
        return matches, {}
    games = list(matches) + list(fixtures or [])
    dated = sorted(str(m.date)[:10] for m in games if m.date)
    if not dated:
        return matches, {}
    year, month = int(dated[0][:4]), int(dated[0][5:7])
    url = BASE.format(code=season_code(year if month >= 7 else year - 1), league=league)
    teams = sorted({m.home for m in games} | {m.away for m in games})
    try:
        cur = parse_matches(fetch(url).decode("utf-8-sig", errors="replace"), f"{league}_season.csv")
    except Exception as exc:                         # noqa: BLE001 - the simulation stands without the signals
        return matches, {"source": url, "error": str(exc)[:120]}
    mapped, _ = _same_names(cur, teams)
    by_pair = {(m.home, m.away): m for m in mapped if m.played and (m.xg or m.market)}
    out, hit = [], 0
    for m in matches:
        src = by_pair.get((m.home, m.away)) if m.played else None
        if src is not None:
            out.append(replace(m, xg=src.xg, market=src.market, over25=src.over25))
            hit += 1
        else:
            out.append(m)
    if hit < 0.5 * len(played):
        return matches, {"source": url, "matched": hit, "played": len(played),
                         "error": "under half the played matches were found in the season's file"}
    return out, {"source": url, "matched": hit, "played": len(played),
                 "note": (f"the results file carries scores only, so the expected goals and closing prices of {hit} of "
                          f"{len(played)} played matches were read from {url} and weighted beside the scores")}


def _simulate(args: dict, _key: str, datasets: dict[str, Path], fetch_history=None) -> dict[str, Any]:
    extra = sorted(set(args) - ALLOWED)
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: {sorted(ALLOWED)}")
    sport = args.get("sport", FOOTBALL)
    if sport not in (FOOTBALL, WIN_LOSS):
        raise ValueError("sport must be football (draws possible, Poisson goals) or win_loss (no draws, score margins)")
    has_file, has_source = args.get("results") is not None, args.get("source") is not None
    if has_file == has_source:
        raise ValueError("give exactly one of results (an uploaded file name) or source (an analysis run's out/ file)")
    if has_file:
        text, name = _named_text(args["results"], datasets, "results")
    else:
        path = source_path(args)
        text, name = path.read_text(encoding="utf-8"), path.name
    matches = parse_matches(text, name)
    history = None
    # Round 20 (EPL): history=[] was refused, and the simulation was lost for a call that meant "no earlier seasons".
    if args.get("history") is not None and args.get("history") != []:
        names = args["history"] if isinstance(args["history"], list) else [args["history"]]
        if not 1 <= len(names) <= 4:
            raise ValueError("history must name 1 to 4 results files of earlier seasons")
        history = []
        for hist_name in names:
            htext, hname = _named_text(hist_name, datasets, "history")
            history.extend(parse_matches(htext, hname))
    fixtures = None
    if args.get("fixtures") is not None:
        ftext, fname = _named_text(args["fixtures"], datasets, "fixtures")
        fixtures = parse_matches(ftext, fname)
    teams = args.get("teams")
    if teams is not None and (not isinstance(teams, list) or not all(isinstance(t, str) for t in teams)):
        raise ValueError("teams must be a list of team names as they appear in the results")
    points = args.get("points", list(DEFAULT_POINTS))
    if (not isinstance(points, list) or len(points) != 3 or not all(isinstance(v, int) and not isinstance(v, bool)
                                                                   for v in points)):
        raise ValueError("points must be three whole numbers: win, draw, loss")
    half_life = args.get("half_life_days", DEFAULT_HALF_LIFE_DAYS)
    if half_life is not None and (not isinstance(half_life, (int, float)) or isinstance(half_life, bool) or half_life <= 0):
        raise ValueError("half_life_days must be a positive number, or null for no time decay")
    prior_sd = args.get("prior_sd", DEFAULT_PRIOR_SD)
    if not isinstance(prior_sd, (int, float)) or isinstance(prior_sd, bool) or prior_sd <= 0:
        raise ValueError("prior_sd must be a positive number")
    band_expansion = args.get("band_expansion_points", 0.0)
    if (not isinstance(band_expansion, (int, float)) or isinstance(band_expansion, bool)
            or not math.isfinite(band_expansion) or band_expansion < 0):
        raise ValueError("band_expansion_points must be a finite nonnegative number")
    games = args.get("games_per_team")
    if games is not None:
        games = _int(args, "games_per_team", 0, 1, 200)
    backtest = args.get("backtest", True)
    if not isinstance(backtest, bool):
        raise ValueError("backtest must be true or false")
    weights = {}
    for key in ("xg_weight", "market_weight"):
        v = args.get(key)
        if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 5):
            raise ValueError(f"{key} must be a number from 0 (leave the signal out) to 5")
        weights[key] = None if v is None else float(v)
    adjustments = _adjustments(args.get("adjustments"))
    if not isinstance(args.get("availability", True), bool):
        raise ValueError("availability must be true or false")
    auto_adj: list[dict] = []
    availability: dict = {}
    if sport == FOOTBALL and fetch_history is not None and args.get("availability", True):
        auto_adj, availability = _auto_availability(matches, fixtures, adjustments, fetch_history)
    auto: dict = {}
    if sport == FOOTBALL and "history" not in args and fetch_history is not None:
        history, auto = _auto_history(matches, fixtures, fetch_history)
    elif sport == FOOTBALL and history and fetch_history is not None:
        history, auto = _complete_history(matches, fixtures, history, fetch_history)
    signals: dict = {}
    if sport == FOOTBALL and fetch_history is not None and auto.get("league"):
        matches, signals = _auto_signals(matches, fixtures, auto["league"], fetch_history)
    result = simulate_season(
        matches, fixtures, sport=sport, n_sims=_int(args, "simulations", 10_000, 10, MAX_SIMS),
        seed=_int(args, "seed", 0, 0, 2**31 - 1), points=tuple(points),
        half_life_days=None if half_life is None else float(half_life), prior_sd=float(prior_sd),
        teams_of_interest=teams, relegation_places=_int(args, "relegation_places", 3, 0, 10),
        top_places=_int(args, "top_places", 4, 0, 10), playoff_places=_int(args, "playoff_places", 8, 1, 30),
        games_per_team=games, backtest=backtest, history=history, adjustments=adjustments + auto_adj,
        band_expansion_points=float(band_expansion), **weights)
    if args.get("outright") is not None:
        if not isinstance(args["outright"], dict):
            raise ValueError("outright must be {title|top_places|relegation: {club: decimal odds or probability}}")
        cmp = compare_outright(result.get("teams") or [], args["outright"], str(args.get("outright_source") or ""))
        result["market_outright"] = cmp
        result.setdefault("notes", []).append(cmp["note"])
    if auto.get("note"):
        result.setdefault("notes", []).insert(0, auto["note"])
        result["auto_history"] = {k: auto[k] for k in ("league", "sources", "matches")}
    elif auto.get("league"):
        result["auto_history"] = {k: auto[k] for k in ("league", "sources", "matches") if k in auto}
    if availability:
        if availability.get("note"):
            result.setdefault("notes", []).insert(0, availability["note"])
        result["auto_availability"] = availability
    if signals:
        if signals.get("note"):
            result.setdefault("notes", []).insert(0, signals["note"])
        result["auto_signals"] = {k: v for k, v in signals.items() if k != "note"}
    if (placeholders := placeholder_rows(text, name)):
        result.setdefault("notes", []).append(f"{placeholders} unplayed rows whose teams are not known yet (such as 'To be "
                                              "announced') were left out of the remaining schedule")
    _league_chart(result)
    return result


CHANCES = (("title", "Title"), ("top_places", "Top places"), ("relegation", "Relegation"), ("playoff", "Playoffs"))


def _league_chart(result: dict) -> None:
    """Every simulation comes with its club-compared chart (owner, 2026-11-27: a prediction that arrives as a table is not
    delivered). The chart is built from the result's own figures in the sandbox; when it cannot be built the simulation still
    stands, with a note saying so."""
    from prophet_agent.artifacts import build_league_pack
    rows = [r for r in result.get("teams") or [] if isinstance(r, dict) and isinstance(r.get("final"), dict)]
    if not rows:
        return
    rows = sorted(rows, key=lambda r: -float(r.get("expected_final", 0.0)))
    flat = [{"team": r["team"], "current": r.get("current", 0.0), "median": r["final"].get("median", r.get("expected_final")),
             "p10": r["final"].get("p10"), "p90": r["final"].get("p90"), **{k: r.get(k) for k, _ in CHANCES}} for r in rows]
    unit = str(result.get("metric") or "points")
    lead = flat[0]["team"]
    try:
        pack = build_league_pack(
            teams=flat, title=f"{lead} finish first on expected points: every club's range and chances",
            note="Simulated from fitted ratings, not observed results. Each club's range stands alone; ranges are not summed.",
            unit=unit, chances=list(CHANCES), paths=result.get("points_paths") or None)
    except Exception as err:                       # noqa: BLE001 - a chart failure never drops the simulation
        result.setdefault("notes", []).append(f"the club comparison chart could not be built: {str(err)[:160]}")
        return
    if not pack.ok:
        result.setdefault("notes", []).append("the club comparison chart could not be built: " + str(pack.stderr)[-160:])
        return
    result["run_id"] = pack.run_id
    result["manifest"] = f"{pack.workdir}/manifest.json"
    result["files"] = [{"path": o.path, "sha256": o.sha256, "bytes": o.bytes} for o in pack.outputs]


VIEW_TEAMS = 6           # team rows in the planner's view when no teams were named
VIEW_PATHS = 6           # teams whose compact points path is shown


def compact_path(path: Any, every: int = 5) -> list:
    """The unplayed part of one team's points path: every ``every``-th game and the last, as [game, median, p10, p90]."""
    if not isinstance(path, list):
        return []
    ahead = [p for p in path if isinstance(p, dict) and not p.get("measured")]
    keep = [p for i, p in enumerate(ahead) if i % every == every - 1 or i == len(ahead) - 1]
    return [[p.get("game"), p.get("median"), p.get("p10"), p.get("p90")] for p in keep]


def _rounded(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 3)
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    return value


def _compact_backtest(bt: Any) -> Any:
    """Each model's overall scores and each comparison's verdict and mean difference (intervals stay in the full result)."""
    if not isinstance(bt, dict) or "comparisons" not in bt:
        return bt
    keep = {k: bt.get(k) for k in ("n_test", "origins", "reading") if k in bt}
    if isinstance(bt.get("models"), dict):        # the overall scores only; per-outcome scores stay in the full result
        keep["models"] = {m: {k: v for k, v in sc.items() if k in ("brier", "rps", "log_loss", "mae")}
                          for m, sc in bt["models"].items() if isinstance(sc, dict)}
    keep["comparisons"] = [{k: c.get(k) for k in ("comparison", "verdict", "mean_difference")}
                           for c in bt.get("comparisons") or [] if isinstance(c, dict)]
    return _rounded(keep)


VIEW_BUDGET = 3250       # characters of the view: the observation (OBS_CHARS 4,000) also carries the call's arguments (round 14: 2,900 left two named NBA teams out once ten better teams were listed)
LEAD_COLUMNS = ("team", "current", "expected_final", "p10", "median", "p90")
SKIP_COLUMNS = ("expected_rank_in_group",)


def _cell(v: Any) -> Any:
    v = _rounded(v)
    return int(v) if isinstance(v, float) and v.is_integer() else v


def team_table(rows: list[dict]) -> dict:
    """Team rows as one table: {"columns": [...], "rows": [[...], ...]}. The final total's 10th, 50th and 90th per cent
    become p10, median and p90; expectations keep one decimal; probabilities three. Columns beyond the lead ones are the
    probabilities the rows carry (playoff, title, top, relegation), in the order first seen."""
    extra: list[str] = []
    for r in rows:
        for k in r:
            if k not in ("team", "current", "expected_final", "final", *SKIP_COLUMNS, *extra):
                extra.append(k)
    cols = [*LEAD_COLUMNS, *extra]
    out = []
    for r in rows:
        final = r.get("final") if isinstance(r.get("final"), dict) else {}
        cell = {**r, "p10": final.get("p10"), "median": final.get("median"), "p90": final.get("p90")}
        if isinstance(cell.get("expected_final"), float):
            cell["expected_final"] = round(cell["expected_final"], 1)
        out.append([_cell(cell.get(c)) for c in cols])
    return {"columns": cols, "rows": out}


def extremes(rows: list[dict]) -> dict:
    """The highest and lowest expected_final and probability over every team row, as {column: [[team, max], [team, min]]}.

    Motivation: panel round 11 (NBA): the view held the 14 teams the call named, and the answer said playoff probabilities
    "range from 72% (Lakers)", while an unnamed team (Spurs) had 73.5 %. A claim across teams needs every team's extremes.
    """
    out: dict = {}
    cols: list[str] = []
    for r in rows:
        for k, v in r.items():
            if k not in ("team", "current", "final", *SKIP_COLUMNS, *cols) and isinstance(v, (int, float)) \
                    and not isinstance(v, bool) and (k == "expected_final" or 0.0 <= v <= 1.0):
                cols.append(k)
    for c in cols:
        vals = [(r.get(c), str(r.get("team"))) for r in rows if isinstance(r.get(c), (int, float))
                and not isinstance(r.get(c), bool)]
        if len(vals) < 2:
            continue
        hi, lo = max(vals), min(vals)
        out[c] = [[hi[1], _cell(round(hi[0], 1) if c == "expected_final" else hi[0])],
                  [lo[1], _cell(round(lo[0], 1) if c == "expected_final" else lo[0])]]
    return out


def skipped_leaders(rows: list[dict], shown: list[dict], limit: int = 10) -> list[list]:
    """Teams not shown whose expected_final is above the lowest shown team's, best first, as compact rows."""
    named = {r.get("team") for r in shown}
    floor = min((r["expected_final"] for r in shown if isinstance(r.get("expected_final"), (int, float))), default=None)
    if floor is None:
        return []
    better = sorted((r for r in rows if r.get("team") not in named and isinstance(r.get("expected_final"), (int, float))
                     and r["expected_final"] > floor), key=lambda r: -r["expected_final"])[:limit]
    out = []
    for r in better:
        final = r.get("final") if isinstance(r.get("final"), dict) else {}
        out.append([r.get("team"), _cell(r.get("current")), _cell(round(r["expected_final"], 1)), _cell(final.get("p10")),
                    _cell(final.get("p90"))])
    return out


def _size(view: dict) -> int:
    return len(json.dumps(view, ensure_ascii=False, separators=(",", ":")))


def _view_trims(out: dict) -> list:
    """Ways to shorten the view, least useful first, each applied once before any named team's row is dropped.

    Round 20261129-185831 (EPL): the call named eight clubs and the view showed one. The file list (778 characters), the
    finishing gaps (692), the notes (740) and the backtest (1,423) left no room in VIEW_BUDGET, so seven named rows went,
    and the composer typed a table for the clubs it could not see. The full result keeps every field; the rows the call
    asked about are what the answer quotes."""
    def files() -> None:
        # The bare paths stay (about 150 characters for the league pack): round 20261129-232627 (EPL) showed only a count,
        # and the evaluator refused the answer for a chart "not confirmed as produced".
        if isinstance(out.get("files"), list):
            out["files"] = [f.get("path") if isinstance(f, dict) else str(f) for f in out["files"]]

    def finishing() -> None:
        if isinstance(out.get("finishing"), list):
            out["finishing"] = out["finishing"][:3]

    def notes() -> None:
        if isinstance(out.get("notes"), list):
            out["notes"] = [str(n)[:160] for n in out["notes"][:4]]

    def backtest() -> None:
        bt = out.get("backtest")
        if isinstance(bt, dict) and isinstance(bt.get("comparisons"), list):
            out["backtest"] = {**{k: v for k, v in bt.items() if k not in ("reading", "comparisons")},
                               "comparisons": [[c.get("comparison"), c.get("verdict")] for c in bt["comparisons"]
                                               if isinstance(c, dict)]}

    def drop_finishing() -> None:
        out.pop("finishing", None)

    def drop_manifest() -> None:
        out.pop("manifest", None)
        out.pop("figure_label", None)

    def drop_notes() -> None:
        out.pop("notes", None)
        out.pop("reading", None)

    def short_note() -> None:
        out["note"] = ("the teams rows here are the simulation's figures for the teams asked about; the full table of every "
                       "team is appended to the answer by code. Do not page through the full result or sum ranges across "
                       "teams; the notes and reading are in the full result.")

    return [files, finishing, notes, backtest, drop_finishing, drop_manifest, drop_notes, short_note]


def observe_simulate(result: dict, teams_of_interest: list | None = None) -> dict:
    """The planner's view, sized to fit one observation: the rows of the teams the call asked about (or the first six) as
    one table, the backtest verdicts, and compact points paths. The full result, with every team, the standings, ratings
    and paths, stays in the ledger.

    Motivation: panel round 4 (EPL) paged eight times through game-by-game paths; round 6 (EPL) lost the path the goal asks
    for when they were dropped; round 7 (NBA) the view was 13,592 characters, so it was clipped and the planner paged
    18 times through the full result. Round 9 (NBA): the call named 15 teams, the view showed the first six by standing
    (only three of them named), and the planner paged 25 times to find the rest, then stated a Brier score no tool produced.
    Round 10 (NBA): the view of 14 named teams was 3,681 characters, but with the call's arguments the observation passed
    4,000, was clipped, and the planner paged 32 times.
    Logic: the teams asked about are the keys of points_paths (simulate_season keeps paths for exactly those teams), unless
    every team has a path. Rows are one table. Paths are dropped first, then rows from the end, until the view fits
    VIEW_BUDGET; what is left out is named.
    """
    if "teams" not in result:
        return result
    rows = [r for r in result.get("teams") or [] if isinstance(r, dict)]
    paths_all = result.get("points_paths") if isinstance(result.get("points_paths"), dict) else {}
    named = [t for t in (teams_of_interest or []) if isinstance(t, str)]
    if not named and paths_all and len(paths_all) < len(rows):
        named = list(paths_all)
    shown = [r for r in rows if r.get("team") in named] if named else []
    shown = shown or rows[:VIEW_TEAMS]
    out = {k: v for k, v in result.items() if k not in ("standings", "ratings", "points_paths", "teams", "backtest",
                                                        "next_matches", "base_rates")}
    if isinstance(result.get("settings"), dict):    # the fields an answer cites; the rest stay in the full result
        out["settings"] = {k: v for k, v in result["settings"].items()
                           if k in ("model", "n_played", "n_remaining", "n_sims", "points_rule", "games_per_team",
                                    "signals", "xg_weight", "market_weight", "adjustments", "half_life_days", "prior_sd",
                                    "band_expansion_points")}
    if isinstance(out.get("auto_availability"), dict):    # the largest shifts only; every club and player stays in the full result
        av = out["auto_availability"]
        out["auto_availability"] = {**{k: v for k, v in av.items() if k != "clubs"},
                                    "clubs": [{k: c[k] for k in ("team", "n_out", "shift") if k in c}
                                              for c in (av.get("clubs") or [])[:5] if isinstance(c, dict)]}
    if "backtest" in result:
        out["backtest"] = _compact_backtest(result["backtest"])
    out["note"] = ("every figure the answer needs is in this view: the teams table (final total p10, median, p90 and "
                   "probabilities), the backtest verdicts and points_path_summary ([game, median, p10, p90], where game is "
                   "the team's game number in the season, played games included; every tenth game and the last); do not "
                   "page through the full result. Do not sum ranges across teams.")
    paths = [(t, compact_path(paths_all[t], every=10)) for t in [r.get("team") for r in shown] if t in paths_all][:VIEW_PATHS]
    if len(shown) < len(rows):
        ext = extremes(rows)
        if ext:
            out["all_teams_extremes"] = ext
        missed = skipped_leaders(rows, shown)
        if missed:
            # Panel round 12 (NBA): the call named ten teams from memory; the current leaders (Spurs, Lakers, 76ers) were
            # not among them and the evaluator refused the answer for "the top teams in each conference".
            out["better_teams_not_named"] = missed
            out["note"] += (" better_teams_not_named: unnamed teams above a named one [team, current, expected_final, p10, "
                            "p90]; a top-teams ranking includes them.")
            out["note"] += " all_teams_extremes: [team, value] high and low over every team; use it for any range across teams."
    left_out: list[str] = []
    trims = _view_trims(out)
    while True:
        out["teams"] = team_table(shown)
        out["points_path_summary"] = dict(paths)
        if len(rows) > len(shown):
            out["teams_not_shown"] = len(rows) - len(shown)
        if left_out:
            out["named_teams_not_shown"] = left_out
        if _size(out) <= VIEW_BUDGET or (not paths and not trims and len(shown) <= 1):
            break
        # Every path goes before any named row (round 12, NBA: one path was kept while nine named teams were dropped).
        if paths:
            paths = paths[:-1]
        elif trims:
            trims.pop(0)()
        elif len(shown) > 1:
            left_out.insert(0, str(shown[-1].get("team")))
            shown = shown[:-1]
    if not out["points_path_summary"]:
        del out["points_path_summary"]
    return out


def simulate_season_tool(datasets: dict[str, Path] | None = None, live: Any = None, fetch_history: Any = None) -> Tool:
    """The tool over the person's files and, when ``live`` (the mission's LiveMounts) is given, every file the mission
    downloaded so far, such as an openfootball JSON landed by download_web_data. Read at each call, as the sandbox does.
    ``fetch_history`` (url -> bytes) lets a football call with no history read earlier seasons itself (_auto_history)."""
    data = dict(datasets or {})

    def files() -> dict[str, Path]:
        return {**data, **(live.mounts() if live is not None else {})}

    return Tool("simulate_season", lambda args, key: _simulate(args, key, files(), fetch_history), idempotent=True,
                observe=observe_simulate)


SIMULATE_SEASON_SPEC = {
    "name": "simulate_season",
    "title": "Season simulation",
    "activity": "Simulating the rest of the season",
    "description": "Fit a sports model on a results file and simulate the rest of the season many times. sport football "
                   "(default): Dixon-Coles Poisson goals with time decay and a low-score correction; the table uses points "
                   "and the usual tie-breaks. sport win_loss (no draws, for example basketball): a score-margin model. Give "
                   "results as a mission CSV (date, home, away, home_goals, away_goals, optional group) or openfootball "
                   "football.json, or as source (an analysis run's out/ file). Remaining matches come from fixtures (a mission "
                   "file), else unplayed rows in results, else for football a double round robin, else for win_loss "
                   "games_per_team per team. Returns per team: final total (median, 10 and 90 per cent), probability of the title, "
                   "top places, relegation (football) or the playoff line (win_loss, per group when a group column is given), "
                   "points or wins paths for teams of interest, and a backtest against equal odds and simple rules with "
                   "measured verdicts. A supplied band_expansion_points value widens each team's 10-90 final-total range by "
                   "that many points or wins on each side without changing expected totals or outcome probabilities. Each "
                   "team's range stands alone; never add ranges across teams. Figures are simulated "
                   "from fitted ratings. Football ratings are only as good as their signals: this season's goals alone "
                   "after a dozen matches mostly measure luck. Give earlier seasons as history and a results file with "
                   "expected goals and bookmaker prices (football-data.co.uk/mmz4281/<YYZZ>/E0.csv, for example 2627 for "
                   "2026/27, carries HxG, AxG and closing prices); the backtest then scores the blend against goals alone "
                   "and against the closing prices, and 'finishing' lists clubs whose goal difference runs ahead of their "
                   "xG. Every call writes league_forecast (club comparison) and league_paths (points paths) charts.",
    "args": {
        "sport": "football (default) or win_loss",
        "results": "name of a results file the mission holds (uploaded, or landed by download_web_data; CSV or football.json), "
                   "a football-data.co.uk season URL (read by the tool), or {run_id, file} of a sandbox run's out/ file",
        "source": "object {run_id, file} naming a results CSV or JSON in an analysis run's out/ folder, instead of results",
        "history": "optional name, or list of up to 4 names, of earlier seasons' results files, each a mission file, a "
                   "football-data.co.uk season URL such as https://football-data.co.uk/mmz4281/2526/E0.csv (every season "
                   "lands as E0.csv, so pass the URLs), or {run_id, file}; used to fit the ratings only "
                   "(early in a season the current results are too few). Club names are matched across sites "
                   "(Manchester City FC = Man City)",
        "xg_weight": "weight of each match's expected goals (HxG, AxG columns) beside its score, 0 to 5 (default 1 when the "
                     "files carry xG, else 0)",
        "market_weight": "weight of the goals implied by each match's bookmaker prices (closing averages AvgCH/AvgCD/AvgCA, "
                         "else Pinnacle, Bet365 or pre-match columns, and the over/under 2.5 price), including priced fixtures "
                         "not yet played, 0 to 5 (default 1 when the files carry prices, else 0)",
        "adjustments": "football, optional: list of {team, shift (log goals, -0.5 to 0.5; -0.1 means about 10% fewer goals "
                       "scored and 10% more conceded), until (optional date it lasts to), reason (injuries, suspensions, a "
                       "manager change, European fixture congestion), evidence (the URL or file)} for what the ratings "
                       "cannot see; size it from the evidence (a key striker out is about -0.05 to -0.1)",
        "availability": "football, optional true or false (default true): read today's injuries, doubts and suspensions from the "
                        "Fantasy Premier League's public data for a season under way and give each affected club a small, bounded, "
                        "time-limited rating shift (a club you adjust yourself keeps your adjustment); the result's auto_availability "
                        "lists them and says which part is read and which is assumed. false leaves it out",
        "outright": "optional market benchmark: {title, top_places, relegation: {club: decimal odds or probability}} from "
                    "bookmaker outright markets; the result names clubs where the model and the market differ by 10 "
                    "points or more",
        "outright_source": "the URL the outright prices were read from",
        "fixtures": "name of a mission file of remaining matches (optional; not needed when the results file lists unplayed matches, as fixturedownload does)",
        "teams": "list of team names to show paths for (optional; default the top four by current standing)",
        "simulations": "number of simulated seasons, 10 to 100000 (default 10000)",
        "seed": "random seed for reproducibility (default 0)",
        "points": "[win, draw, loss] points, football only (default [3, 1, 0])",
        "half_life_days": "time-decay half life in days, or null for none (default 365; with no dates, in matches)",
        "prior_sd": "prior standard deviation of a team rating (default 0.5)",
        "band_expansion_points": "optional finite nonnegative amount from the matching cut and model in league_backtest; added "
                                 "to both ends of each final-total interval, leaving expected totals and probabilities fixed. "
                                 "When the matching history_market backtest recommends an expansion, pass that exact value; "
                                 "the finish check verifies it was applied",
        "relegation_places": "bottom places relegated, football (default 3)",
        "top_places": "places counted as top, football (default 4)",
        "playoff_places": "places in the playoff line, win_loss, per group (default 8)",
        "games_per_team": "games per team in the full season, win_loss with no fixtures (for example 82)",
        "backtest": "true to run the rolling backtest (default true)",
    },
}
