"""Match-probability forecasts are recorded when delivered and scored with the Brier score once the match is played.

The scorecard scored only number forecasts, so a Premier League simulation left nothing to check (owner, 2026-12-24).
"""
from __future__ import annotations

from prophet_agent.forecast import sports as S
from prophet_agent.runtime import outcome_record as orec

CSV = (b"Div,Date,HomeTeam,AwayTeam,FTHG,FTAG\n"
       b"E0,02/01/2027,Arsenal,Chelsea,2,0\n"
       b"E0,03/01/2027,Leeds,Fulham,,\n")


def _history():
    sim = {"next_matches": [{"date": "2027-01-02", "home": "Arsenal", "away": "Chelsea", "p": [0.6, 0.25, 0.15]},
                            {"date": "2027-01-03", "home": "Leeds", "away": "Fulham", "p": [0.4, 0.3, 0.3]},
                            {"date": "2026-12-01", "home": "Leeds", "away": "Arsenal", "p": [0.2, 0.3, 0.5]}],
           "base_rates": [0.45, 0.25, 0.3], "auto_history": {"league": "E0"}}
    return [{"kind": "tool", "tool": "simulate_season", "args": {}, "result": {}, "full": sim}]


def test_upcoming_matches_are_recorded_once_and_past_ones_are_not(tmp_path):
    p = tmp_path / "outcomes.jsonl"
    assert orec.record(_history(), "2026-12-24", p) == 2
    assert orec.record(_history(), "2026-12-25", p) == 0
    rows = orec.read(p)
    assert [r["home"] for r in rows] == ["Arsenal", "Leeds"] and rows[0]["results_url"].endswith("/2627/E0.csv")


def test_a_played_match_is_scored_against_the_base_rate(tmp_path):
    p = tmp_path / "outcomes.jsonl"
    orec.record(_history(), "2026-12-24", p)
    got = orec.score(orec.read(p), lambda url: CSV)["E0"]
    assert (got["scored"], got["pending"]) == (1, 1)
    assert round(got["brier"], 4) == round(0.4 ** 2 + 0.25 ** 2 + 0.15 ** 2, 4)
    assert round(got["base_brier"], 4) == round(0.55 ** 2 + 0.25 ** 2 + 0.3 ** 2, 4)


def test_a_results_file_that_cannot_be_read_leaves_the_matches_pending(tmp_path):
    p = tmp_path / "outcomes.jsonl"
    orec.record(_history(), "2026-12-24", p)

    def boom(url):
        raise OSError("down")

    assert orec.score(orec.read(p), boom)["E0"]["pending"] == 2


def test_the_season_simulation_reports_probabilities_for_the_next_matches():
    teams = ["A", "B", "C", "D"]
    played = [S.Match(f"2026-08-{i:02d}", h, a, 2 if h < a else 0, 1) for i, (h, a) in
              enumerate([(h, a) for h in teams for a in teams if h != a] * 2, start=1)]
    future = [S.Match("2027-01-02", "A", "B", None, None), S.Match("2027-01-09", "C", "D", None, None)]
    out = S.simulate_season(played, future, n_sims=200, seed=0, backtest=False)
    assert [m["home"] for m in out["next_matches"]] == ["A", "C"]
    assert all(abs(sum(m["p"]) - 1) < 1e-3 for m in out["next_matches"])
    assert abs(sum(out["base_rates"]) - 1) < 1e-3
