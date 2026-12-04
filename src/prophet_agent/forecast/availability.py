"""Club availability from the Fantasy Premier League's public data (injuries, doubts, suspensions), as a bounded rating shift.

Why: an English Premier League forecast that names no injury, suspension or squad effect is a table of results and prices only
(round 20261204-123516, EPL: "No explicit adjustment for European congestion or key injuries was made"; the research lanes found
no structured injury data for any of 20 clubs). The game's bootstrap file is public JSON with no key: each player's status
(available, doubtful, injured, suspended, left), the chance of playing the next round, minutes and points. It is the nearest thing
to a measured availability signal for the 20 clubs that needs no lane and no page to be read.

Logic: a club's loss share is the sum, over its unavailable or doubtful players, of the player's season points times the chance of
missing the next round, divided by the club's total points (players who have left, status 'u', are not in the squad). The shift is
minus ELASTICITY times the loss share, capped at CAP (log goals, the unit simulate_season's adjustments use) and lasting
HORIZON_DAYS, since a status says nothing about how long a player stays out.

What is measured and what is assumed: the statuses, chances, points and the shares are read from the source. ELASTICITY, CAP and
HORIZON_DAYS are assumptions: no history of statuses was available to fit them, so the shift is small by construction and the result
says so. A shift under MIN_SHIFT is not applied."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
ELASTICITY = 0.3      # log-goal shift per unit of loss share (assumed, not fitted)
CAP = 0.08            # largest shift a club takes (log goals: about 8 % fewer goals scored and more conceded)
MIN_SHIFT = 0.005     # below this the club is left unadjusted
HORIZON_DAYS = 28     # how long an availability status is taken to last (assumed)
OVERLAP = 0.6         # share of the simulation's clubs the source must hold for it to be the same league
RECENT_DAYS = 60      # the simulation's last played match must be this recent for a status read today to apply


def parse(raw: bytes | str) -> dict:
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("teams"), list) or not isinstance(data.get("elements"), list):
        raise ValueError("not the Fantasy Premier League bootstrap file")
    return data


def _miss(player: dict) -> float:
    """The chance the player misses the next round, from the source's own chance of playing (or its status when none is given)."""
    status, chance = player.get("status"), player.get("chance_of_playing_next_round")
    if isinstance(chance, (int, float)) and not isinstance(chance, bool):
        return min(1.0, max(0.0, 1.0 - chance / 100.0))
    return 1.0 if status in ("i", "s", "n") else (0.25 if status == "d" else 0.0)


def club_availability(data: dict) -> list[dict]:
    """One row per club: {team, loss_share, n_out, players [{player, status, chance, points}], shift}."""
    names = {t.get("id"): str(t.get("name") or "") for t in data["teams"] if isinstance(t, dict)}
    squads: dict[Any, list[dict]] = defaultdict(list)
    for p in data["elements"]:
        if isinstance(p, dict) and p.get("status") != "u" and p.get("team") in names:
            squads[p["team"]].append(p)
    rows = []
    for tid, players in squads.items():
        total = sum(max(0, p.get("total_points") or 0) for p in players)
        if total <= 0:
            continue
        out, lost = [], 0.0
        for p in players:
            if p.get("status") == "a":
                continue
            miss = _miss(p)
            points = max(0, p.get("total_points") or 0)
            if miss <= 0 or points <= 0:
                continue
            lost += points * miss
            out.append({"player": str(p.get("web_name") or ""), "status": p.get("status"),
                        "chance": p.get("chance_of_playing_next_round"), "points": points})
        share = lost / total
        rows.append({"team": names[tid], "loss_share": round(share, 4), "n_out": len(out),
                     "players": sorted(out, key=lambda r: -r["points"])[:3], "shift": round(-min(CAP, ELASTICITY * share), 4)})
    return sorted(rows, key=lambda r: r["shift"])


def adjustments(rows: list[dict], today: date, current: str = "") -> list[dict]:
    """The simulate_season adjustments for the clubs whose shift is large enough, each with its reason and evidence."""
    until = (today + timedelta(days=HORIZON_DAYS)).isoformat()
    out = []
    for r in rows:
        if abs(r["shift"]) < MIN_SHIFT:
            continue
        who = ", ".join(f"{p['player']} ({'out' if p['status'] in ('i', 's', 'n') else 'doubtful'})" for p in r["players"])
        out.append({"team": r["team"], "shift": r["shift"], "until": until,
                    "reason": (f"{r['n_out']} players unavailable ({who}), {100 * r['loss_share']:.1f}% of the club's season points"
                               f"{', ' + current if current else ''}; shift = -{ELASTICITY} x share, capped at {CAP}")[:200],
                    "evidence": URL})
    return out
