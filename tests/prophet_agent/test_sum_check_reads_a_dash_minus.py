"""The sum check reads a figure written with a dash minus sign as negative.

Motivation vs Logic
Motivation (panel rounds of 30 December 2026 and 1 January 2027): "–3.56 SD" was read as 3.56 and reported as a wrong sum
against -3.561; 2 of 132 findings were this. The writer is told of such findings and asked to correct the figure.
Logic: when the result is negative and the quote writes the stated figure with a minus of any kind, the sign is that minus.
A dash between two figures is a range and stays one.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime.claim_check import check_calculations


def _found(stated, quote, expression):
    findings, checked, _ = check_calculations([{"stated_result": stated, "quote": quote, "expression": expression}])
    assert checked == 1
    return findings


@pytest.mark.parametrize("stated,quote", [
    ("3.56", "median 4.85% to 3.6%, \u20133.56 SD"),
    ("\u20133.56", "median 4.85% to 3.6%, \u20133.56 SD"),
    ("\u22123.56", "a level shift of \u22123.56 SD"),
])
def test_a_dash_minus_is_a_minus(stated, quote):
    assert _found(stated, quote, "(3.6 - 4.85) / 0.351") == []


def test_a_positive_figure_for_a_negative_sum_is_still_wrong():
    assert _found("3.56", "a rise of 3.56 SD", "(3.6 - 4.85) / 0.351")


def test_a_range_dash_is_not_a_minus():
    assert _found("3.56", "between 1.2\u20133.56 SD", "(3.6 - 4.85) / 0.351")


def test_a_wrong_size_with_a_dash_is_still_wrong():
    assert _found("\u20132.00", "a level shift of \u20132.00 SD", "(3.6 - 4.85) / 0.351")
