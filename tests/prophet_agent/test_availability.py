"""Club availability from the game's public player statuses: the pure shift, the tool wiring, the family count.

Motivation: round 20261204-123516 (EPL) said "no explicit adjustment for European congestion or key injuries was made" and the
research lanes found no structured injury data for any of 20 clubs. The data below is synthetic (a hand-built bootstrap-shaped
dict), not an observed squad list."""
import json
from datetime import date, timedelta

from prophet_agent.forecast import availability as av
from prophet_agent.forecast.sports import Match
from prophet_agent.tools import sports_tool as st

TODAY = date(2026, 12, 4)


def _bootstrap(n_clubs=10, hurt=None):
    """n_clubs clubs, 4 players each with 100 points; `hurt` = {club index: [(status, chance)]} for the first players."""
    teams = [{"id": i + 1, "name": f"Club {i}"} for i in range(n_clubs)]
    elements, hurt = [], hurt or {}
    for i in range(n_clubs):
        for j in range(4):
            status, chance = (hurt.get(i, []) + [("a", None)] * 4)[j]
            elements.append({"team": i + 1, "web_name": f"P{i}{j}", "status": status, "chance_of_playing_next_round": chance,
                             "total_points": 100})
    return {"teams": teams, "elements": elements, "events": [{"name": "Gameweek 13", "is_current": True}]}


def _matches(n_clubs=10, last_played=TODAY - timedelta(days=3)):
    names = [f"Club {i}" for i in range(n_clubs)]
    played = [Match((last_played - timedelta(days=k)).isoformat(), names[k % n_clubs], names[(k + 1) % n_clubs], 1, 0)
              for k in range(12)]
    left = [Match((TODAY + timedelta(days=1 + k)).isoformat(), names[k % n_clubs], names[(k + 3) % n_clubs], None, None)
            for k in range(8)]
    return played + left


def _fetch(data):
    return lambda url: json.dumps(data).encode()


def test_shift_is_the_points_share_of_players_out_times_the_chance_they_miss():
    rows = av.club_availability(_bootstrap(hurt={0: [("i", 0)], 4: [("d", 50)]}))
    out, doubtful = (next(r for r in rows if r["team"] == t) for t in ("Club 0", "Club 4"))
    assert out["n_out"] == 1 and out["loss_share"] == 0.25 and out["shift"] == round(-av.ELASTICITY * 0.25, 4)
    assert doubtful["loss_share"] == 0.125                           # 100 x 0.5 / 400
    assert all(r["shift"] == 0 for r in rows if r["team"] not in ("Club 0", "Club 4"))


def test_shift_is_capped_and_a_departed_player_is_not_counted():
    data = _bootstrap(hurt={1: [("s", 0)] * 4})
    assert next(r for r in av.club_availability(data) if r["team"] == "Club 1")["shift"] == -av.CAP
    data = _bootstrap(hurt={2: [("u", 0)]})                          # left the club: out of the squad, not out for a match
    assert next(r for r in av.club_availability(data) if r["team"] == "Club 2")["n_out"] == 0


def test_adjustments_carry_reason_evidence_and_an_expiry_and_skip_a_tiny_shift():
    rows = av.club_availability(_bootstrap(hurt={0: [("i", 0)]}))
    adj = av.adjustments(rows, TODAY, "Gameweek 13")
    assert [a["team"] for a in adj] == ["Club 0"]
    assert adj[0]["until"] == (TODAY + timedelta(days=av.HORIZON_DAYS)).isoformat() and adj[0]["evidence"] == av.URL
    assert "Gameweek 13" in adj[0]["reason"] and adj[0]["shift"] < 0


def test_a_season_under_way_takes_the_shifts_and_reports_what_is_assumed():
    adj, info = st._auto_availability(_matches(), None, [], _fetch(_bootstrap(hurt={0: [("i", 0)], 3: [("d", 25)]})), today=TODAY)
    assert {a["team"] for a in adj} == {"Club 0", "Club 3"} and info["applied"] == 2
    assert "assumption" in info["assumption"] or "not fitted" in info["assumption"]
    assert info["gameweek"] == "Gameweek 13" and info["read_on"] == TODAY.isoformat()


def test_a_club_the_call_adjusted_keeps_the_calls_adjustment():
    mine = [{"team": "Club 0", "shift": -0.02, "until": None, "reason": "manager", "evidence": "https://example.org/x"}]
    adj, _ = st._auto_availability(_matches(), None, mine, _fetch(_bootstrap(hurt={0: [("i", 0)], 3: [("i", 0)]})), today=TODAY)
    assert {a["team"] for a in adj} == {"Club 3"}


def test_a_finished_season_another_league_or_an_unreadable_source_adds_nothing():
    data = _bootstrap(hurt={0: [("i", 0)]})
    old = _matches(last_played=TODAY - timedelta(days=200))
    assert st._auto_availability(old, None, [], _fetch(data), today=TODAY) == ([], {})
    other = [Match(m.date, m.home.replace("Club", "Team"), m.away.replace("Club", "Team"), m.home_goals, m.away_goals)
             for m in _matches()]
    assert st._auto_availability(other, None, [], _fetch(data), today=TODAY) == ([], {})
    played_only = [m for m in _matches() if m.played]
    assert st._auto_availability(played_only, None, [], _fetch(data), today=TODAY) == ([], {})

    def boom(url):
        raise OSError("offline")
    adj, info = st._auto_availability(_matches(), None, [], boom, today=TODAY)
    assert adj == [] and "offline" in info["error"]


def test_the_availability_family_counts_only_when_a_shift_was_applied_and_the_view_stays_small():
    from prophet_agent.runtime import prediction_quality as pq
    call = {"kind": "tool", "tool": "simulate_season", "args": {"results": "in/r.csv"},
            "result": {"ok": True, "auto_availability": {"applied": 3}}}
    assert "availability" in pq._read_families([call], "sports_league")
    none = {**call, "result": {"ok": True, "auto_availability": {"applied": 0}}}
    assert "availability" not in pq._read_families([none], "sports_league")
    big = {"teams": [{"team": "A"}], "auto_availability": {"applied": 9, "source": av.URL, "clubs": [
        {"team": f"C{i}", "n_out": 2, "shift": -0.05, "players": [{"player": "x"}] * 3} for i in range(9)]}}
    view = st.observe_simulate(big)["auto_availability"]
    assert len(view["clubs"]) == 5 and all("players" not in c for c in view["clubs"]) and view["applied"] == 9


def test_a_scenario_labelled_judgement_cannot_cite_a_market_price_as_its_evidence():
    from prophet_agent.runtime import prediction_quality as pq

    def sc(*rows):
        return [{"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": list(rows)}, "result": {"ok": True}}]
    bad = {"name": "Fed holds higher for longer", "probability": 0.3, "probability_source": "judgement",
           "evidence": "fed-funds futures price a hold"}
    out = pq.check_scenario_label_consistent(sc(bad))
    assert out["ok"] is False and out["severity"] == "warn" and "Fed holds" in out["detail"]
    fine = {**bad, "evidence": "my judgement, not market pricing"}
    assert pq.check_scenario_label_consistent(sc(fine))["ok"] is True
    assert pq.check_scenario_label_consistent(sc({**bad, "probability_source": "market"}))["ok"] is True
    assert pq.check_scenario_label_consistent([]) is None
    assert any(c["name"] == "scenario_label_consistent" for c in pq.prediction_checks(sc(bad)))


def test_the_view_shows_the_time_decay_the_ratings_were_fitted_with():
    """Round 20261204-183655 (EPL): the view left out half_life_days (365, the default), the answer wrote 'half-life 180 days' and
    'market-weight 0.5' from nowhere, and ended partial on 180."""
    view = st.observe_simulate({"teams": [{"team": "A"}], "settings": {"half_life_days": 365.0, "prior_sd": 0.5, "market_weight": 1.0,
                                                                        "xg_weight": 1.0, "seed": 3}})
    assert view["settings"]["half_life_days"] == 365.0 and view["settings"]["prior_sd"] == 0.5 and "seed" not in view["settings"]
