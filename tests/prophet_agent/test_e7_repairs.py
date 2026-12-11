"""Audit 2026-12-09, item E7: the lower-severity defects the reviewer reported."""
from __future__ import annotations

from prophet_agent.runtime import contracts, goal, grounding


def _sim(team_probs):
    return [{"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"teams": team_probs}}]


def test_a_line_naming_a_club_and_any_other_side_still_checks_the_clubs_figure():
    obs = _sim([{"team": "Arsenal", "title": 0.552, "top4": 0.97}, {"team": "Liverpool", "title": 0.2, "top4": 0.8}])
    wrong = "Arsenal's title probability is 61%, more than any other side."
    assert contracts._team_probabilities(wrong, obs), "a wrong figure for the named club must be refused"
    right = "Arsenal's title probability is 55.2%, more than any other side's 20%."
    assert contracts._team_probabilities(right, obs) == []
    assert contracts._team_probabilities("Any side in the top six has above a 40% chance of Europe.", obs) == []


def test_a_found_break_with_a_conditional_word_is_still_dated():
    found = "The scan found a level shift in 2020-03, which would explain the jump."
    assert grounding.claimed_shift_dates(found), "a reported finding is checked even with 'would' in it"
    assert grounding.claimed_shift_dates("Scenario: -25% level shift if recession starts Jan 2027.") == []


def test_a_grouped_figure_on_a_date_is_read_whole():
    dates = ["2026-10-31", "2026-11-30"]
    assert grounding.misdated_figures("Gold closed at 4,350 on 2026-11-30.", dates, [4120, 4350]) == []
    bad = grounding.misdated_figures("Gold closed at 4,350 on 2026-10-31.", dates, [4120, 4350])
    assert bad and bad[0].startswith("4,350 on 2026-10-31")
    assert grounding.misdated_figures("2026-11-30: 4,350", dates, [4120, 4350]) == []


def test_a_series_saved_again_moves_to_the_newest_place():
    def saved(run, file, step):
        return {"kind": "tool", "tool": "official_series", "args": {"series": file}, "step": step,
                "result": {"source": {"run_id": run, "file": file}, "points": 10}}
    history = [saved("r0", "first.json", 0)] + [saved(f"r{i}", f"s{i}.json", i) for i in range(1, 7)] + [saved("r0", "first.json", 9)]
    listed = goal._tool_saved_series(history)
    assert len(listed) == 6 and "first.json" in listed[-1]
