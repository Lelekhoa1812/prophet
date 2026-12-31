"""The answer's driver table marks a size its cited source does not print (owner, 31 December 2026: mark the row).

Motivation: the console and the driver map file marked such rows; the table written into the answer still showed the figure,
under a heading saying a size counts only when the page cited prints it. Nothing is refused.
"""
from __future__ import annotations

from prophet_agent.runtime import driver_quality as dq

FETCH = {"kind": "tool", "tool": "web_fetch", "step": 1, "args": {"url": "https://fred.stlouisfed.org/series/FEDFUNDS"},
         "result": {"text": "FRED FEDFUNDS monthly average: 3.88 per cent in November 2026. Gold spot 4,512 dollars."}}
GOAL = "What drives the gold price over the next year?"


def _table(extra=(), **finding):
    f = {"family": "monetary", "signal": "Fed policy rate", "kind": "researched", "direction": "down", "effect": "lowers gold",
         "route": ["Fed", "Yields", "Gold"], "evidence": "FRED FEDFUNDS monthly average", **finding}
    record = {"kind": "tool", "tool": "driver_map", "step": 2, "result": {"coverage": {}},
              "args": {"action": "record", "target": "gold price", "findings": [f]}}
    block = dq.view_block([FETCH, *extra, record], GOAL)
    return next(line for line in block.splitlines() if line.startswith("| monetary"))


def test_a_size_the_cited_source_does_not_print_is_marked():
    assert "4.33% (not found in this run: 4.33%)" in _table(magnitude="4.33%")


def test_a_size_the_source_prints_is_not_marked():
    row = _table(magnitude="3.88%")
    assert "3.88%" in row and "not found" not in row


def test_an_unfound_current_level_is_marked_as_both():
    row = _table(magnitude="4.33%", magnitude_kind="level")
    assert "current level, not an effect: 4.33% (not found in this run: 4.33%)" in row, row


def test_a_long_size_keeps_its_mark():
    row = _table(magnitude="4.33% " + "on the assumption that the committee holds for longer " * 3)
    assert "(not found in this run: 4.33%)" in row, row


# Owner, 31 December: two wordings. A figure another call of the run printed is a wrong citation, not an unseen number.
ELSEWHERE = {"kind": "tool", "tool": "web_fetch", "step": 1, "args": {"url": "https://example.test/rates"},
             "result": {"text": "Expected policy rate next year: 4.33 per cent. Gold support 2,750 dollars."}}


def test_a_size_only_another_call_prints_says_the_cited_source():
    row = _table(magnitude="4.33%", extra=[ELSEWHERE])
    assert "(not in the cited source: 4.33%)" in row and "this run" not in row, row


def test_both_kinds_are_named_apart():
    row = _table(magnitude="4.33% now, against 6.71%", extra=[ELSEWHERE])
    assert "(not in the cited source: 4.33%; not found in this run: 6.71%)" in row, row
