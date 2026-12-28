"""driver_map reads the names live planners actually send.

AURATE 251c7e4e (2026-12-28): the first record used `records`, the second wrapped the call in `driver_map`, a later
call wrote one finding at the top level, and two records omitted `kind`. GOLD f27de9ee sent `drivers` with `name` and
`source`. Each of those calls was refused, so the map was late or missing. Aliases keep the research; they do not
invent a finding that has no evidence.
"""
from __future__ import annotations

from prophet_agent.tools.fundamentals_tool import _driver_map


def _finding(**extra):
    row = {"family": "inflation", "signal": "CPI 3.1% y/y", "kind": "researched",
           "direction": "up", "effect": "Board tends to raise the cash rate",
           "evidence": "https://www.rba.gov.au/monetary-policy/about.html"}
    row.update(extra)
    return row


def test_records_is_read_as_findings():
    out = _driver_map({"action": "record", "target": "RBA cash rate",
                       "records": [_finding(kind=None, how_it_acts="Board tends to raise the cash rate",
                                            certainty="medium")]}, "k")
    assert [f["family"] for f in out["findings"]] == ["inflation"]
    assert out["findings"][0]["kind"] == "researched"
    assert "raise the cash rate" in out["findings"][0]["effect"]


def test_drivers_from_the_gold_shape_are_recorded():
    out = _driver_map({"drivers": [{
        "name": "US Federal Reserve policy rate",
        "latest_level": "Federal funds target range 4.00% to 4.25%",
        "direction_on_gold": "Higher real yields raise gold's opportunity cost",
        "source": "https://seekingalpha.com/article/4976555-feds-interest-rate-decision-december-2026",
        "size": "No quantified estimate found.",
        "timing": "Policy affects gold with a lag",
    }]}, "k")
    got = out["findings"][0]
    assert got["family"] == "us_federal_reserve_policy_rate"
    assert "4.00%" in got["signal"]
    assert got["kind"] == "researched"
    assert "seekingalpha.com" in got["evidence"]


def test_a_finding_written_at_the_top_level_is_recorded():
    out = _driver_map({"action": "record", "family": "inflation",
                       "signal": "CPI relative to the 2-3 per cent band",
                       "evidence": "https://www.rba.gov.au/monetary-policy/about.html",
                       "route": "inflation above band -> Board raises target",
                       "size": "not published", "confidence": "high",
                       "overlaps": "employment"}, "k")
    assert out["findings"][0]["family"] == "inflation"
    assert out["findings"][0]["kind"] == "researched"


def test_the_wrapper_key_driver_map_is_ignored():
    out = _driver_map({"action": "record", "driver_map": "RBA cash rate target drivers",
                       "target": "RBA cash rate", "findings": [_finding()]}, "k")
    assert out["findings"][0]["family"] == "inflation"


def test_a_record_with_no_evidence_is_still_refused():
    import pytest
    with pytest.raises(ValueError, match="evidence"):
        _driver_map({"action": "record", "records": [
            {"family": "inflation", "signal": "CPI 3%", "kind": "researched"}]}, "k")
