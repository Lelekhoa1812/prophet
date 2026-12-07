"""Scenario evidence is checked when scenario_forecast is called, not only at finish.

Round 20261207-131450 (GOLD 5a07c4e9): three scenario_forecast calls cited sources no call of the mission returned, and the
trace check ran only at finish. The call is now refused with the sources the mission did return."""
from prophet_agent.runtime import prediction_quality as pq


def _web(url_text, url):
    return {"kind": "tool", "tool": "web_fetch", "args": {"url": url},
            "result": {"text": url_text, "url": url}}


def test_a_shift_citing_a_source_nobody_returned_is_refused_with_the_returned_sources():
    history = [_web("Gold rose after the Fed signal. Source: https://www.kitco.com/charts/livego", "https://www.kitco.com/charts/livego")]
    scen = [{"name": "Fed cuts faster", "probability": 0.2, "shift_pct": -3, "evidence": "https://kalshi.com/markets/fed-funds-rate"}]
    msg = pq.scenario_evidence_refusal(scen, history)
    assert msg is not None
    assert "Fed cuts faster" in msg and "kalshi.com" in msg
    assert "https://www.kitco.com/charts/livego" in msg, "the refusal names what the mission did return"


def test_a_shift_citing_a_returned_source_is_accepted():
    history = [_web("Gold rose. https://www.kitco.com/charts/livego", "https://www.kitco.com/charts/livego")]
    scen = [{"name": "Fed cuts faster", "probability": 0.2, "shift_pct": -3, "evidence": "https://www.kitco.com/charts/livego"}]
    assert pq.scenario_evidence_refusal(scen, history) is None


def test_a_step_citation_is_accepted_and_a_path_is_not_checked():
    history = [_web("text", "https://example.org/a")]
    scen = [{"name": "by step", "probability": 0.2, "shift_pct": -3, "evidence": "web_fetch step 1"},
            {"name": "priced path", "probability": 0.2, "path_of": "market_path", "evidence": "https://nowhere.example/x"}]
    assert pq.scenario_evidence_refusal(scen, history) is None


def test_with_no_sources_the_refusal_says_to_fetch_one_first():
    msg = pq.scenario_evidence_refusal([{"name": "x", "probability": 0.2, "shift_pct": 2,
                                         "evidence": "https://kalshi.com/markets/fed-funds-rate"}], [])
    assert msg is not None and "fetch a source first" in msg


def test_a_truncation_note_is_coverage_not_a_level_shift_date():
    """Round 20261207-131450 (GOLD): 'Series truncated at December 1971' was read as a level shift in 1971."""
    from prophet_agent.runtime import grounding as g
    assert g.claimed_shift_dates("- **Regime break**: Series truncated at December 1971 (end of Bretton Woods).") == []
    # A real claimed shift in a year still counts
    got = g.claimed_shift_dates("The scan found a level shift in December 1971.")
    assert got and got[0][0] == 1971


def test_a_finding_citing_an_unfetched_page_is_refused_before_it_is_recorded():
    """Round 20261207-141948 (AURATE 2ef96a03, GOLD 80b56279): findings citing unfetched pages were dropped after the call."""
    history = [_web("CPI rose. https://www.rba.gov.au/statistics/cpi.html", "https://www.rba.gov.au/statistics/cpi.html")]
    findings = [{"family": "sentiment", "signal": "consumer confidence", "kind": "researched", "direction": "up",
                 "effect": "confidence lifts spending", "evidence": "https://www.melbourneinstitute.com/confidence"}]
    msg = pq.driver_evidence_refusal(findings, history)
    assert msg is not None and "sentiment" in msg and "melbourneinstitute" in msg
    assert "https://www.rba.gov.au/statistics/cpi.html" in msg, "the refusal names the sources the mission returned"


def test_a_finding_citing_a_returned_page_is_accepted():
    history = [_web("CPI rose. https://www.rba.gov.au/statistics/cpi.html", "https://www.rba.gov.au/statistics/cpi.html")]
    findings = [{"family": "inflation", "signal": "cpi", "kind": "researched", "direction": "up", "effect": "x",
                 "evidence": "https://www.rba.gov.au/statistics/cpi.html"}]
    assert pq.driver_evidence_refusal(findings, history) is None
