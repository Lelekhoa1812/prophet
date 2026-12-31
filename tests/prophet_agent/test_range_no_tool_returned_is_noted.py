"""A stated prediction range that no forecast or backtest tool returned gets a note under the answer (31 December 2026).

Motivation: a sub-agent typed "band = 0.02" into its code and the answer's headline called 0.6579 to 0.6979 an 80%
prediction interval. The cell had printed it, so the figure check passed it.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime.answer_facts import untooled_ranges

TSFM = {"kind": "tool", "tool": "timesfm_forecast", "args": {},
        "result": {"forecast": {"q10": [0.6612, 0.6401], "q90": [0.7034, 0.7255]}}}
HEADLINE = "The forecast is a flat 0.6779 with an 80% prediction interval of [0.6579, 0.6979]."


def test_a_range_from_a_typed_band_is_noted():
    note = untooled_ranges(HEADLINE, [TSFM])
    assert note and "0.6579 to 0.6979" in note and "forecast or backtest tool" in note, note


def test_a_sub_agents_backtest_range_counts():
    lane = {"kind": "subagent", "evidence": [{"kind": "tool", "tool": "calibrate_intervals", "args": {},
                                              "result": {"rows": [{"lower": 0.6579, "upper": 0.6979}]}}]}
    assert untooled_ranges(HEADLINE, [TSFM, lane]) is None


@pytest.mark.parametrize("line", [
    "TimesFM's 80% range for January is 0.66 to 0.70.",
    "The 80% range widens from 0.640 to 0.726 by June.",
    "The market-implied 80% range is 0.61 to 0.75.",
    "The Fed funds target range is 4.25–4.50%.",
    "Economists' forecast range is 0.65 to 0.72.",
    "The 10–90 range is shown in the table.",
    "| Jan 2027 | 0.6779 | 80% interval 0.6579 to 0.6979 |",
])
def test_ranges_a_tool_returned_or_that_are_not_the_answers_own_are_left(line):
    assert untooled_ranges(line, [TSFM]) is None, untooled_ranges(line, [TSFM])


def test_a_code_cells_printed_range_is_not_a_tool_range():
    cell = {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"stdout": "q10 0.6579 q90 0.6979", "q10": 0.6579,
                                                                            "q90": 0.6979}}
    assert untooled_ranges(HEADLINE, [cell])


# Saved answers: a step number read as a bound, and a tool's range rounded with "roughly".
@pytest.mark.parametrize("line", [
    "The 10-90% band widens from 0.6612 at month 1 to 0.7255 by month 2.",
    "The 80% range is roughly 0.66 to 0.71 in January.",
    "The 80% prediction interval widens from about 0.640–0.726 by June.",
])
def test_step_numbers_and_rounded_bounds_are_not_noted(line):
    assert untooled_ranges(line, [TSFM]) is None, untooled_ranges(line, [TSFM])


def test_the_named_range_has_no_stray_punctuation():
    note = untooled_ranges("The 80% range spans 7,053 to 12,319, and widens.", [TSFM])
    assert note.endswith("returned the range 7,053 to 12,319."), note


# Review, 31 December: a tool's figures said in millions or as percentages are the same range.
@pytest.mark.parametrize("returned, line", [
    ((1_200_000, 1_300_000), "The 80% prediction interval is $1.2 million to $1.3 million."),
    ((0.021, 0.029), "The 80% prediction interval is 2.1% to 2.9%."),
    ((45_000, 52_000), "The 80% range is 45 thousand to 52 thousand."),
])
def test_scaled_and_percent_wordings_match_the_tools_figures(returned, line):
    tool = {"kind": "tool", "tool": "timesfm_forecast", "args": {}, "result": {"q10": [returned[0]], "q90": [returned[1]]}}
    assert untooled_ranges(line, [tool]) is None, untooled_ranges(line, [tool])


def test_an_absurd_number_in_a_result_is_skipped_not_raised():
    tool = {"kind": "tool", "tool": "timesfm_forecast", "args": {}, "result": {"q10": [10**400], "q90": [1]}}
    assert untooled_ranges(HEADLINE, [tool])


# Live run of 31 December: the centre range in the same sentence was named beside the interval.
def test_a_centre_range_is_not_named_as_an_interval():
    note = untooled_ranges("The forecast is centred on 0.62–0.63, with an 80 % interval of roughly 0.59–0.66.", [TSFM])
    assert note.endswith("returned the range 0.59 to 0.66."), note


def test_the_not_run_line_does_not_claim_code_made_the_figures():
    from prophet_agent.runtime.answer_facts import timesfm_not_run
    line = timesfm_not_run([{"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"stdout": "saved"}}])
    assert line == ("TimesFM was not run for this answer: any forecast figures here come from the run's own code or the "
                    "model's judgement."), line


def test_a_long_list_of_unprinted_figures_is_cut_and_only_figures_still_in_the_answer_are_named():
    from prophet_agent.runtime.answer_facts import unprinted_figures
    text = " ".join(f"0.{n:03d}" for n in range(101, 126))
    note = unprinted_figures(text, [f"0.{n:03d}" for n in range(101, 126)] + ["7.77"])
    assert "0.101" in note and "0.121" not in note and note.endswith("and 5 more.") and "7.77" not in note, note
    assert unprinted_figures("no figures here", ["7.77"]) is None and unprinted_figures(text, []) is None
