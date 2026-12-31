"""The code-written accuracy paragraph says whose line and whose range it is talking about.

Motivation (second AUD/USD run, 2026-12-31): the delivered centre was the recent average change, and the paragraph said
"the centre line is no better than the simple rule" and quoted the coverage of TimesFM's own range as if it were the pack's.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import contracts

FACTS = {"origins": 12, "horizon": 6, "timesfm_mase": 0.373, "baseline_mase": 0.34, "best_baseline": "drift",
         "verdict": "no_clear_difference", "backtest_coverage": 0.917, "random_walk": None}


def _say(monkeypatch, centre, **more):
    monkeypatch.setattr(contracts, "trust_facts", lambda _h: {**FACTS, **more})
    result = {"run_id": "a" * 32, "forecast": {"centre": {"rule": centre}}}
    history = [{"kind": "tool", "tool": "forecast_report", "args": {} if centre == "timesfm" else {"centre": centre},
                "result": result, "full": result}]
    return contracts.trust_statement(history)


def test_a_rule_centre_is_named_and_its_range_is_said_to_be_unscored(monkeypatch):
    text = _say(monkeypatch, "recent_drift")
    assert "no better than the simple rule" not in text, text
    assert "The delivered centre line is the recent average change" in text, text
    assert "TimesFM's own 10-90% range held" in text and "was not scored" in text, text


def test_a_timesfm_centre_reads_as_before(monkeypatch):
    text = _say(monkeypatch, "timesfm")
    assert "so the centre line is no better than the simple rule." in text, text
    assert "In that backtest the 10-90% range held" in text and "was not scored" not in text, text


@pytest.mark.parametrize("source", ["calibrated", "checked"])
def test_a_range_checked_around_its_own_line_is_not_called_unscored(monkeypatch, source):
    drawn = {"band_source": source, "band_coverage": 0.81, "band_windows": 12}
    text = _say(monkeypatch, "naive", drawn_band=drawn)
    assert "was not scored" not in text, text
    assert "TimesFM's own 10-90% range held" in text and "81" in text, text
