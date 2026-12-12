"""Rounds 20261212-174739 and 20261212-183947 (SPX): the market sentence code appends gave the year-end bracket market's median
and 10-90% range (7,176; 6,661 to 7,544). The market-range check knew only the options benchmark's ranges and the figure check
only stored numbers, so both failed a verified answer on a sentence code wrote; the panel corpus showed it. One reading of the
bracket quantiles now serves the sentence and both checks."""
from __future__ import annotations

from prophet_agent.runtime import grounding, market_block, prediction_quality

BRACKETS = [{"label": f"{lo:,} to {lo + 199.99:,.2f}", "yes": p, "thin": False}
            for lo, p in ((6400, 0.05), (6600, 0.10), (6800, 0.20), (7000, 0.25), (7200, 0.25), (7400, 0.10), (7600, 0.05))]
EVENT = {"title": "S&P close price end of 2026?", "url": "https://kalshi.com/markets/kxinxy", "ends": "2026-12-31",
         "coherent": True, "markets": BRACKETS}
HISTORY = [{"kind": "tool", "tool": "prediction_markets", "args": {},
            "result": {"as_of": "2026-12-12", "events": [EVENT]}},
           {"kind": "tool", "tool": "market_benchmark", "args": {},
            "result": {"implied_range": [{"months": 1, "q10": 6500.0, "q90": 7300.0}]}}]


def _sentence():
    b = market_block.bracket_quantiles(HISTORY)[0]
    return (b, f"The bracket market on the year-end close implies a median of {b['q50']:,.0f} and a 10-90% range of "
               f"{b['q10']:,.0f} to {b['q90']:,.0f}.")


def test_one_reading_of_the_bracket_quantiles():
    b, _ = _sentence()
    assert b["month"] == "2026-12" and b["q10"] < b["q50"] < b["q90"]


def test_the_range_check_accepts_the_bracket_markets_own_range():
    _, sentence = _sentence()
    assert prediction_quality.check_market_ranges(sentence, HISTORY) is None


def test_a_range_no_market_gives_still_fails():
    text = "The market implies a 10-90% range of 6,100 to 7,950."
    assert prediction_quality.check_market_ranges(text, HISTORY) is not None


def test_the_figure_check_accepts_the_computed_quantiles():
    _, sentence = _sentence()
    assert grounding.unverified(sentence, HISTORY, "") == []
