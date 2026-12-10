"""Repairs from panel round 20261211-081915 (GOLD, SPX)."""
from __future__ import annotations

from prophet_agent.runtime import grounding
from prophet_agent.runtime.goal import UNVERIFIED_REASON, _ground_result


def test_a_variance_regime_change_is_not_a_level_shift_count():
    """SPX: "four level shifts (...) and one variance regime change" was read as one level shift against the scan's four."""
    text = ("- Scan found **four level shifts** (1996-11-01, 2016-12-01, 2020-11-01, 2024-02-01) and one variance regime "
            "change (2008-10 to 2009-03, volatility x3.2).")
    assert [n for n, _ in grounding.claimed_shift_counts(text)] == [4]
    assert [n for n, _ in grounding.claimed_shift_counts("Two volatility regime shifts were found.")] == []
    # The counts this check was built for are still read.
    assert [n for n, _ in grounding.claimed_shift_counts("Two unexplained regime shifts detected.")] == [2]
    assert [n for n, _ in grounding.claimed_shift_counts("The scan found 7 level shifts.")] == [7]


def _partial(answer):
    return {"status": "partial", "iterations": 3, "answer": answer, "reason": UNVERIFIED_REASON, "unverified": ["5,500"]}


def test_a_figure_whose_line_was_removed_after_the_loop_no_longer_holds_the_answer():
    """GOLD: the only unsupported figure sat in an outside-context line that the outside check removed after the loop."""
    out = _ground_result(_partial("The forecast pack is delivered and its range is in the table."), [], "forecast gold")
    assert out["status"] == "met" and "unverified" not in out and "reason" not in out


def test_an_unsupported_figure_still_in_the_answer_keeps_it_partial():
    out = _ground_result(_partial("Gold peaked above $5,500 in mid-2026."), [], "forecast gold")
    assert out["status"] == "partial" and "5,500" in out["unverified"]


def test_other_partial_answers_are_not_restored():
    failed = {**_partial("The forecast pack is delivered."), "contract_failures": ["answer_shift_count_matches"]}
    assert _ground_result(failed, [], "forecast gold")["status"] == "partial"
    pending = {**_partial("The forecast pack is delivered."), "pending_tools": ["timesfm_forecast"]}
    assert _ground_result(pending, [], "forecast gold")["status"] == "partial"
    stalled = {"status": "partial", "answer": "The forecast pack is delivered.", "reason": "stalled", "unverified": ["1"]}
    assert _ground_result(stalled, [], "forecast gold")["status"] == "partial"
    assert _ground_result({**_partial(""), "answer": ""}, [], "forecast gold")["status"] == "partial"
