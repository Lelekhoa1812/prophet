"""The checker is shown where each figure of the answer stands in the evidence, and judges whether that place is about the same thing.

"100,000" passed the figure check because an unrelated programme carries that number (owner, 2026-12-24: the judge checks it; no new
blocking rule).
"""
from __future__ import annotations

from prophet_agent import prompts
from prophet_agent.runtime import claim_check

EVIDENCE = ("The 100,000 Homes programme was launched in 2014 by a charity in the United States. "
            "Rents rose 4.2% over the year to September. Unrelated page 7 of 12.")


def test_each_figure_is_listed_with_the_words_around_it():
    places = claim_check.figure_places("The cap would cost 100,000 jobs and rents rose 4.2% in 2026.", EVIDENCE)
    assert any(p.startswith("100,000:") and "Homes programme" in p for p in places)
    assert any(p.startswith("4.2%:") and "Rents rose" in p for p in places)
    assert not any(p.startswith("2026") for p in places)          # a year names a period, not a figure


def test_a_figure_printed_without_its_comma_is_still_found():
    assert claim_check.figure_places("About 100000 jobs.", EVIDENCE)[0].startswith("100000:")


def test_a_figure_nothing_printed_is_left_to_the_other_lists():
    assert claim_check.figure_places("It will reach 55,321.", EVIDENCE) == []


def test_the_checker_is_given_the_places_and_told_what_to_do_with_them():
    user = claim_check._messages("goal", "It would cost 100,000 jobs.", EVIDENCE)[1]["content"]
    assert "Where the answer's figures appear" in user and "Homes programme" in user
    assert "unrelated" in prompts.current("checker").text and "Where the answer's figures appear" in prompts.current("checker").text
