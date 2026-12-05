"""Mission 10, M10-3: the season simulator is scored on past seasons' final tables, and the harness runs it for a league goal.

Seasons here are synthetic (seeded double round robins from fixed team strengths), so no figure is an observed result.
"""
import datetime as dt

import numpy as np
import pytest

from prophet_agent.forecast import sports as sp
from prophet_agent.runtime import goal
import importlib
lb = importlib.import_module("prophet_agent.tools.league_backtest_tool")

TEAMS = [f"Club {c}" for c in "ABCDEFGHIJ"]


def _season(year: int, strength: dict[str, float], seed: int) -> list[sp.Match]:
    rng = np.random.default_rng(seed)
    pairs = [(h, a) for h in strength for a in strength if h != a]
    rng.shuffle(pairs)
    start = dt.date(year, 8, 10)
    out = []
    for k, (h, a) in enumerate(pairs):
        lam = np.exp(0.25 + strength[h] - strength[a] + 0.1)
        mu = np.exp(0.25 + strength[a] - strength[h])
        out.append(sp.Match((start + dt.timedelta(days=k // 5 * 7)).isoformat(), h, a, int(rng.poisson(lam)),
                            int(rng.poisson(mu))))
    return out


def _seasons(n=4):
    strength = {t: 0.6 - 0.12 * i for i, t in enumerate(TEAMS)}
    return [(f"{2020 + i}/{(21 + i) % 100:02d}", _season(2020 + i, strength, i)) for i in range(n)]


def test_rating_model_beats_pace_on_stable_strengths():
    res = sp.season_backtest(_seasons(), cuts=(8, 12), n_sims=200)
    assert res["seasons_scored"] == ["2021/22", "2022/23", "2023/24"]
    by = {(s["cut"], s["model"]): s for s in res["summary"]}
    # Strengths do not change between seasons, so earlier seasons must help the early cut.
    assert by[(8, "goals_history")]["mae"] < by[(8, "goals_only")]["mae"]
    assert by[(8, "goals_history")]["mae"] < by[(8, "pace")]["mae"]
    assert {"brier_title", "brier_top4", "brier_relegation"} <= set(by[(12, "history_market")])
    assert "brier_title" not in by[(8, "pace")]
    assert "band_coverage_80" not in by[(8, "pace")]
    assert all(isinstance(p["mae_gain_pct"], float) for p in res["paired"])


def test_season_backtest_reports_held_out_final_points_band_coverage():
    res = sp.season_backtest(_seasons(3), cuts=(8,), n_sims=100)
    scored = [r for r in res["rows"] if r["model"] == "history_market"]
    assert scored
    for row in scored:
        assert row["band_nominal_coverage"] == 0.8
        assert row["band_n"] == len(TEAMS)
        assert row["band_coverage_80"] == pytest.approx(row["band_covered"] / row["band_n"])
    summary = next(s for s in res["summary"] if s["cut"] == 8 and s["model"] == "history_market")
    assert summary["band_coverage_80"] == pytest.approx(
        sum(r["band_covered"] for r in scored) / sum(r["band_n"] for r in scored))


def test_interval_expansion_is_a_finite_sample_80th_percentile_of_prior_misses():
    assert sp._conformal_expansion([0, 0, 0, 2, 4, 6, 8, 10, 12]) == 10
    assert sp._conformal_expansion([]) == 0


def test_next_season_expansion_uses_the_locked_closer_and_width_rule():
    q, selected, ratio = sp._recommended_band_expansion([0] * 7 + [1, 2, 3], 0.70, 0.80, 10, 3)
    assert (q, selected, ratio) == (2.0, True, 1.4)
    assert sp._recommended_band_expansion([0] * 7 + [1, 2, 3], 0.78, 0.80, 10, 3)[1] is False
    assert sp._recommended_band_expansion([0] * 7 + [1, 2, 3], 0.60, 0.50, 10, 3)[1] is False
    assert sp._recommended_band_expansion([0] * 7 + [1, 2, 3], 0.60, 0.80, 10, 2)[1] is False
    assert sp._recommended_band_expansion([0] * 7 + [3, 4, 5], 0.60, 0.80, 1, 3)[1] is False


def test_season_backtest_expands_only_from_earlier_seasons(monkeypatch):
    def fixed_bands(matches, **kwargs):
        teams = sorted({m.home for m in matches} | {m.away for m in matches})
        return {"teams": [{"team": t, "expected_final": 40.0,
                           "final": {"p10": 0.0, "p50": 10.0, "p90": 20.0},
                           "title": 0.1, "top_places": 0.4, "relegation": 0.3} for t in teams]}

    monkeypatch.setattr(sp, "simulate_season", fixed_bands)
    seasons = _seasons(4)
    res = sp.season_backtest(seasons, cuts=(8,), n_sims=100)
    rows = [r for r in res["rows"] if r["model"] == "history_market"]
    assert [r["band_calibration_n"] for r in rows] == [0, 10, 20]
    assert rows[0]["band_expansion_points"] == 0
    assert rows[1]["band_expansion_points"] > 0
    assert all(r["band_calibrated_covered"] >= r["band_covered"] for r in rows)
    summary = next(s for s in res["summary"] if s["cut"] == 8 and s["model"] == "history_market")
    assert summary["band_coverage_80_calibrated"] == pytest.approx(
        summary["band_calibrated_covered"] / summary["band_n"], abs=0.0005)
    assert summary["band_expansion_recommended_next"] is True
    assert summary["band_expansion_points_next"] > 0

    changed = list(seasons)
    label, final = changed[-1]
    changed[-1] = (label, [sp.Match(m.date, m.home, m.away,
                                   (m.home_goals or 0) + 5 if i == 0 else m.home_goals,
                                   m.away_goals, m.group) for i, m in enumerate(final)])
    second = sp.season_backtest(changed, cuts=(8,), n_sims=100)
    last = next(r for r in second["rows"] if r["model"] == "history_market" and r["season"] == rows[-1]["season"])
    assert last["band_expansion_points"] == rows[-1]["band_expansion_points"]


def test_simulation_band_expansion_keeps_expected_points_fixed():
    strength = {t: 0.6 - 0.12 * i for i, t in enumerate(TEAMS)}
    matches = _season(2024, strength, 19)
    known = matches[:40]
    fixtures = [sp.Match(m.date, m.home, m.away, None, None, m.group) for m in matches[40:]]
    raw = sp.simulate_season(known, fixtures, n_sims=100, seed=7, backtest=False)
    widened = sp.simulate_season(known, fixtures, n_sims=100, seed=7, backtest=False, band_expansion_points=2.0)
    raw_by = {r["team"]: r for r in raw["teams"]}
    wide_by = {r["team"]: r for r in widened["teams"]}
    for team in TEAMS:
        assert wide_by[team]["expected_final"] == raw_by[team]["expected_final"]
        assert wide_by[team]["final"]["p10"] <= raw_by[team]["final"]["p10"]
        assert wide_by[team]["final"]["p90"] >= raw_by[team]["final"]["p90"]
    assert any("2 points" in note and "expected totals and outcome probabilities are unchanged" in note
               for note in widened["notes"])


def test_partial_season_is_not_scored_and_one_season_is_refused():
    seasons = _seasons(3)
    seasons[-1] = (seasons[-1][0], seasons[-1][1][:40])
    res = sp.season_backtest(seasons, cuts=(8,), n_sims=100)
    assert res["seasons_scored"] == ["2021/22"]
    with pytest.raises(ValueError, match="at least two"):
        sp.season_backtest(seasons[:1])


def test_promoted_clubs_are_those_missing_from_the_latest_history_season():
    hist = _season(2023, {t: 0.0 for t in TEAMS[:8] + ["Old X", "Old Y"]}, 1)
    assert sp.promoted_clubs(hist, TEAMS) == ["Club I", "Club J"]
    assert sp.promoted_clubs([], TEAMS) == []


def test_promoted_prior_moves_a_new_club_below_the_mean():
    played = _season(2024, {t: 0.0 for t in TEAMS}, 3)[:50]
    plain = sp.fit_dixon_coles(played, teams=TEAMS)
    shifted = sp.fit_dixon_coles(played, teams=TEAMS, prior_means={"Club J": sp.PROMOTED_PRIOR})
    j, T = TEAMS.index("Club J"), len(TEAMS)
    assert shifted.theta[j] < plain.theta[j] and shifted.theta[T + j] < plain.theta[T + j]


def test_tool_fetches_complete_seasons_only_and_reports_missing():
    seasons = dict(_seasons(4))
    csv_of = {}
    for label, ms in seasons.items():
        rows = ["Div,Date,HomeTeam,AwayTeam,FTHG,FTAG"] + [
            f"E0,{dt.date.fromisoformat(m.date):%d/%m/%Y},{m.home},{m.away},{m.home_goals},{m.away_goals}" for m in ms]
        csv_of[lb.season_code(int(label[:4]))] = "\n".join(rows).encode()
    asked = []

    def get(url):
        asked.append(url)
        code = url.split("/")[-2]
        if code not in csv_of:
            raise lb.market.MarketError("HTTP 404")
        return csv_of[code]

    res = lb._run({"seasons": 5, "cuts": [8]}, "k", get=get, today=lambda: dt.date(2024, 11, 28))
    assert [u.split("/")[-2] for u in asked] == ["1920", "2021", "2122", "2223", "2324"]
    assert all(u.startswith("https://football-data.co.uk/") for u in asked)
    assert res["missing"][0]["season"] == "2019/20"
    assert res["seasons_scored"] == ["2021/22", "2022/23", "2023/24"]
    view = lb.observe(res)
    assert view["summary"] and view["paired"] and "never a sum" in view["next"]
    assert any("raw 10-90 final-points coverage" in line for line in view["summary"])
    assert any("prior-season walk-forward expansion coverage" in line for line in view["summary"])
    with pytest.raises(ValueError, match="league must be"):
        lb._run({"league": "XX"}, "k", get=get)


def test_complete_seasons_follow_the_august_start():
    assert lb.complete_seasons(dt.date(2026, 11, 28), 2) == [2024, 2025]
    assert lb.complete_seasons(dt.date(2026, 5, 1), 2) == [2023, 2024]


def test_default_backtest_uses_the_full_ten_season_window_for_calibration(monkeypatch):
    asked = []

    def get(url):
        asked.append(url)
        return b"Div,Date,HomeTeam,AwayTeam,FTHG,FTAG\nE0,12/08/26,A,B,1,0\n"

    seen = {}

    def fake_backtest(seasons, cuts):
        seen["seasons"] = seasons
        seen["cuts"] = cuts
        return {"summary": [], "paired": [], "rows": [], "seasons_scored": [], "figure_label": "measured"}

    monkeypatch.setattr(lb, "season_backtest", fake_backtest)
    lb._run({"cuts": [12]}, "k", get=get, today=lambda: dt.date(2026, 11, 28))
    assert len(asked) == 10
    assert [label for label, _ in seen["seasons"]] == [
        "2016/17", "2017/18", "2018/19", "2019/20", "2020/21",
        "2021/22", "2022/23", "2023/24", "2024/25", "2025/26",
    ]
    assert seen["cuts"] == (12,)


def test_harness_runs_the_league_backtest_once_for_a_football_goal():
    tools = {"league_backtest": object()}
    g = "Predict the final 2026/27 English Premier League table"
    step = goal._league_backtest_step(g, [], tools)
    assert step["tool"] == "league_backtest" and step["args"] == {"league": "E0"}
    done = [{"kind": "tool", "tool": "league_backtest", "error": None}]
    assert goal._league_backtest_step(g, done, tools) is None
    assert goal._league_backtest_step("Forecast the NBA standings", [], tools) is None
    assert goal._league_backtest_step(g, [], {}) is None


def test_pi_ratings_move_towards_the_winner_and_feed_the_season_backtest():
    """Mission 10 batch 2: pi-ratings (Constantinou and Fenton 2013) as a rating candidate in the season backtest."""
    from prophet_agent.forecast import sports as S
    ms = [S.Match(f"2025-08-{d:02d}", "A", "B", 3, 0) for d in range(1, 11)]
    R, seen = S.pi_ratings(ms)
    assert R["A"][0] > 0 > R["B"][1] and seen[0] == (0.0, 1) and seen[-1][0] > 0
