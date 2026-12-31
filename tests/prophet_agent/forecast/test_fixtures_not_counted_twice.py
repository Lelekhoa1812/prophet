"""A fixtures file that lags the results must not count a played match twice.

EPL runs of 22 December 2026: the fixtures file still listed up to 15 scored matches as unplayed, under the same date, and
they were played a second time in the simulation. All data here is synthetic, from a fixed seed; no figure is observed."""
import datetime as dt

import numpy as np

from prophet_agent.forecast import sports as S
from prophet_agent.forecast.sports import Match

NAMES = [f"Club {i:02d}" for i in range(8)]                 # 56 matches in a double round robin


def _season(rounds: int = 1, seed: int = 3, start: str = "2026-08-01") -> list[Match]:
    """Every ordered pair ``rounds`` times, a match a day, with random scores."""
    rng = np.random.default_rng(seed)
    day = dt.date.fromisoformat(start)
    pairs = [(h, a) for _ in range(rounds) for h in NAMES for a in NAMES if h != a]
    return [Match((day + dt.timedelta(days=4 * i)).isoformat(), h, a, int(rng.poisson(1.3)), int(rng.poisson(1.1)))
            for i, (h, a) in enumerate(pairs)]


def _unplayed(matches: list[Match], shift: int = 0) -> list[Match]:
    move = dt.timedelta(days=shift)
    return [Match((dt.date.fromisoformat(m.date) + move).isoformat(), m.home, m.away, None, None) for m in matches]


def _run(results, fixtures, **kw):
    out = S.simulate_season(results, fixtures, n_sims=200, seed=1, backtest=False, **kw)
    return out["settings"]["n_played"], out["settings"]["n_remaining"], out["notes"]


def test_lagging_rows_are_counted_once():
    season = _season()
    played, remaining, notes = _run(season[:40], _unplayed(season))
    assert (played, remaining) == (40, 16)
    assert any("40 fixture rows without a score" in n for n in notes)


def test_a_day_of_difference_is_still_the_same_match():
    season = _season()
    assert _run(season[:40], _unplayed(season, shift=1))[:2] == (40, 16)


def test_a_league_that_meets_twice_at_each_ground_keeps_its_second_meeting():
    season = _season(rounds=2)                              # 112 matches; the second meetings are months later
    assert _run(season[:56], _unplayed(season[56:]))[:2] == (56, 56)


def test_rows_without_dates_are_kept():
    season = _season()
    undated = [Match(None, m.home, m.away, m.home_goals, m.away_goals) for m in season]
    fixtures = [Match(None, m.home, m.away, None, None) for m in season]
    assert _run(undated[:40], fixtures)[1] == 56


def test_another_sport_keeps_every_row():
    rng = np.random.default_rng(7)
    season = [Match(m.date, m.home, m.away, 2 * int(rng.integers(40, 50)), 2 * int(rng.integers(40, 50)) + 1) for m in _season()]
    assert _run(season[:40], _unplayed(season), sport="win_loss")[1] == 56
