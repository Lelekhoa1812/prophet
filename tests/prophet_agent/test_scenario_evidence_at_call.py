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


def _finding(family, evidence):
    return {"family": family, "signal": f"{family} signal", "kind": "researched", "direction": "up", "effect": "x",
            "evidence": evidence}


def test_a_finding_citing_a_sub_agent_or_a_step_is_accepted_as_a_scenario_is():
    """Round 20261211-090251 (AURATE 6f74807d): eleven driver_map records cited "sub-agent a1, step 5" and every one was
    refused, while scenario_forecast took the same citation. The run stalled with an answer the evaluator had passed."""
    report = {"kind": "subagent", "agent_id": "a1", "step": 2,
              "evidence": [_web("Cash rate held at 4.85%. https://www.rba.gov.au/x", "https://www.rba.gov.au/x")]}
    history = [_web("CPI rose. https://www.rba.gov.au/statistics/cpi.html", "https://www.rba.gov.au/statistics/cpi.html"),
               report]
    cited = [_finding("monetary_policy", "sub-agent a1, step 2"), _finding("inflation", "web_fetch step 1")]
    assert pq.driver_evidence_refusal(cited, history) is None
    # A page no call fetched is still refused beside them, and a sub-agent this mission never ran cites nothing.
    msg = pq.driver_evidence_refusal(cited + [_finding("commodities_energy", "https://fred.stlouisfed.org/series/DCOILBRENTEU"),
                                              _finding("sentiment", "sub-agent a9")], history)
    assert msg is not None and msg.startswith("2 findings") and "DCOILBRENTEU" in msg and "a9" in msg


def test_driver_state_counts_a_finding_the_call_accepted():
    """The refusal and driver_state share the predicate: a recorded finding citing a sub-agent covers its family."""
    report = {"kind": "subagent", "agent_id": "a1",
              "evidence": [_web("Cash rate held at 4.85%. https://www.rba.gov.au/x", "https://www.rba.gov.au/x")]}
    rec = {"kind": "tool", "tool": "driver_map", "result": {"ok": True},
           "args": {"action": "record", "domain": "policy_rate",
                    "findings": [{"family": "monetary_policy", "signal": "cash rate held", "kind": "researched",
                                  "direction": "flat", "effect": "the board held the rate at 4.85%",
                                  "evidence": "sub-agent a1, RBA statement"}]}}
    state = pq.driver_state([report, rec], "forecast the RBA cash rate", "policy_rate")
    assert [f["family"] for f in state["good"]] == ["monetary_policy"] and state["untraced"] == []
    alone = pq.driver_state([rec], "forecast the RBA cash rate", "policy_rate")
    assert alone["good"] == [] and len(alone["untraced"]) == 1, "with no such sub-agent the finding traces to nothing"
