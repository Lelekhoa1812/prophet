"""Mission 19: driver validity, replayed on the stored reads of real panel answers.

The fixtures under fixtures/mission19 hold the stored driver_scan rows, risk_regime indices, event_calendar read, recession model
and scenario arguments of the panel missions 9fd7fbd6 and 17fcd04f (GOLD), 368e2665 (AURATE) and cf4f8621 (SPX) of 2026-12-07, and
the answer lines that failed to match them. The figures in them are the stored ones of those live runs (real staging data); no
figure here is a synthetic result."""
import copy
import json
from pathlib import Path

from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime import driver_quality as dq
from prophet_agent.runtime import goal
from prophet_agent.runtime import prediction_quality as pq

FIX = Path(__file__).parent / "fixtures" / "mission19"


def hist(name):
    return json.loads((FIX / f"{name}.history.json").read_text())


def lines(name):
    return json.loads((FIX / f"{name}.answer_lines.json").read_text())


GOLD = "gold_9fd7fbd6"


# ---------------------------------------------------------------------------------------------- the driver scan claims
def test_gold_9fd7fbd6_won_claims_contradict_the_stored_scan_and_are_rewritten_to_it():
    h, text = hist(GOLD), "\n".join(lines(GOLD))
    c = dq.check_driver_test_claims(text, h)
    assert not c["ok"] and c["severity"] == "block"
    assert "DFII10" in c["detail"] and "no evidence" in c["detail"] and "DTWEXBGS" in c["detail"] and "harmful" in c["detail"]
    fixed = dq.fix_driver_test_claims(text, h)
    assert "Won: MASE gain 0.12" not in fixed and "correlation –0.31" not in fixed
    assert "DFII10: no evidence (MASE gain -2.3%, 7/11 windows)" in fixed
    assert "DTWEXBGS: harmful (MASE gain -6.6%, 5/10 windows)" in fixed
    assert dq.check_driver_test_claims(fixed, h)["ok"]
    assert [x for x in fixed.splitlines() if x.startswith("| Economic | US real yields")][0].endswith("|"), "the row keeps its cells"


def test_an_adopted_driver_may_be_called_a_winner_and_a_negated_line_is_not_a_claim():
    h = hist(GOLD)
    adopted = copy.deepcopy(h)
    for r in adopted[0]["full"]["drivers"]:
        if r["id"] == "DFII10":
            r["verdict"].update(decision="adopt", mase_gain_pct=4.2)
    claim = "| Real rates | US 10-yr real yield (DFII10) 2.79% | Yes | Won: MASE gain 4.2% |"
    assert dq.check_driver_test_claims(claim, adopted)["ok"]
    assert not dq.check_driver_test_claims(claim, h)["ok"]
    assert dq.check_driver_test_claims("Real rates (DFII10): tested as a covariate, no evidence of a gain.", h)["ok"]
    assert dq.check_driver_test_claims("Real rates (DFII10): not a covariate; the model read it.", h)["ok"]
    assert dq.check_driver_test_claims("The answer.", []) is None


def test_the_code_written_scan_block_is_not_read_as_a_claim():
    h = hist(GOLD)
    text = "Intro.\nDriver scan (written by code from the stored scan): each was a covariate.\n| real rates | DFII10 | won 7/11 | no evidence |"
    assert dq.check_driver_test_claims(text, h)["ok"]


# ------------------------------------------------------------------------------------------------- GPR and EPU readings
def test_gold_9fd7fbd6_gpr_regime_and_event_study_claims_are_checked_against_risk_regime():
    h, text = hist(GOLD), "\n".join(lines(GOLD))
    c = dq.check_risk_readings(text, h)
    assert not c["ok"] and "59th percentile, regime mid" in c["detail"] and "measured: false" in c["detail"]
    fixed = dq.fix_risk_readings(text, h)
    assert "low regime, 11th percentile" not in fixed and "mid regime, 59th percentile" in fixed
    assert "+$100–300/oz" not in fixed and "assumption" in fixed
    assert dq.check_risk_readings(fixed, h)["ok"]


def test_gold_17fcd04f_gpr_78th_percentile_is_replaced_by_the_stored_59th():
    h, text = hist("gold_17fcd04f"), "\n".join(lines("gold_17fcd04f"))
    assert "GPR index at 142 (78th percentile" in text
    c = dq.check_risk_readings(text, h)
    assert not c["ok"] and "59th percentile" in c["detail"]
    assert "59th percentile" in dq.fix_risk_readings(text, h)


def test_a_reading_that_matches_the_stored_index_passes():
    h = hist("spx_cf4f8621")
    good = "Risk regime: economic policy uncertainty, United States (Baker-Bloom-Davis EPU) stood at 185.91 in 2026-11, 73% of its last ten years (regime high)."
    assert dq.check_risk_readings(good, h)["ok"]
    bad = good.replace("73%", "20%").replace("regime high", "regime low")
    assert not dq.check_risk_readings(bad, h)["ok"]
    assert "73% of its last ten years" in dq.fix_risk_readings(bad, h) and "regime high" in dq.fix_risk_readings(bad, h)
    assert dq.check_risk_readings("GPR at the 59th percentile of ten years, mid regime.", h)["ok"]
    assert dq.check_risk_readings("anything", []) is None


# ----------------------------------------------------------------------------------------------------- release figures
def test_aurate_368e2665_unemployment_figure_differs_from_the_abs_release_the_calendar_read():
    h, text = hist("aurate_368e2665"), "\n".join(lines("aurate_368e2665"))
    assert "4.1% Oct 2026" in text
    c = dq.check_release_figures(text, h)
    assert not c["ok"] and "4.9" in c["detail"] and "ABS Labour Force" in c["detail"]
    good = "| Economic | Unemployment | 4.9% Oct 2026 (ABS) | Tight labour market | Mixed | Researched |"
    assert dq.check_release_figures(good, h)["ok"]
    for other in ("IMF WEO: unemployment 4.2% in 2026 (October 2026 edition)", "Unemployment 4.1% in September 2026",
                  "Youth unemployment 9.8% October 2026"):
        assert dq.check_release_figures(other, h)["ok"], other


def test_a_release_figure_is_replaced_by_the_calendars_and_the_attribution_follows():
    h = hist("aurate_368e2665")
    row = "| Economic | Unemployment | 4.1% Oct 2026 (sub-agent a4, ABS) | Tight labour market | Mixed | Researched |"
    fixed = dq.fix_release_figures(row, h)
    assert "4.9% Oct 2026 (event calendar, official release)" in fixed and "4.1" not in fixed and "sub-agent" not in fixed
    assert dq.check_release_figures(fixed, h)["ok"]
    seven = "| Economic | Labour market | Unemployment 4.1% (Oct 2026), participation 67.2% — ABS [`sub-agent a4 report (step 24)`] | x |"
    out = dq.fix_release_figures(seven, h)
    assert "Unemployment 4.9% (Oct 2026), participation 67.2%" in out and dq.check_release_figures(out, h)["ok"]
    assert dq.fix_release_figures("The RBA lifted the cash rate to 4.35% in November 2026.", h) == \
        "The RBA lifted the cash rate to 4.85% in November 2026."
    assert dq.fix_release_figures("Nothing to fix.", h) == "Nothing to fix."


def test_the_cash_rate_decision_figure_is_checked_for_its_month():
    h = hist("aurate_368e2665")
    assert not dq.check_release_figures("The RBA lifted the cash rate to 4.35% in November 2026.", h)["ok"]
    assert dq.check_release_figures("The RBA lifted the cash rate to 4.85% in November 2026.", h)["ok"]
    assert dq.check_release_figures("The cash rate is forecast at 4.35% in November 2026 by one bank.", h)["ok"]


# ------------------------------------------------------------------------------- what counts as a quantified driver
def F(family, signal, kind="researched"):
    return {"family": family, "signal": signal, "kind": kind, "direction": "up", "effect": "e", "evidence": "x"}


def test_not_retrieved_records_of_368e2665_are_gaps_not_research():
    gaps = [F("fiscal_policy", "Budget 2026-27 and MYEFO November 2026: underlying cash balance, net debt, and stimulus measures not "
                               "retrieved from official sources (budget.gov.au 404)"),
            F("commodities_energy", "Brent crude (FRED DCOILBRENTEU) and WTI (FRED DCOILWTICO) not downloaded; oil price outlook 2026 "
                                    "not researched"),
            F("sentiment", "Westpac-Melbourne Institute Consumer Confidence: no official publisher page with latest index value and "
                           "date was successfully read"),
            F("financial_conditions", "ASX 30-day interbank cash rate futures (YIB) curve out to 2031: blocked by consent wall")]
    assert all(dq.is_empty_finding(f) for f in gaps)
    real = [F("inflation", "RBA trimmed mean inflation year-ended Sep 2026: 3.8%"),
            F("labour_market", "ABS Labour Force October 2026: unemployment 4.9% (seasonally adjusted)")]
    assert not any(dq.is_empty_finding(f) for f in real) and all(dq.is_quantified_finding(f) for f in real)
    assert not dq.is_quantified_finding(F("activity", "GDP is growing at a moderate pace"))
    assert not dq.is_quantified_finding(F("activity", "GDP grew 0.5%"))     # no date: a figure with no date is not a reading


def test_depth_gaps_need_four_quantified_families_and_one_dated_political_or_geopolitical_driver():
    gaps = dq.depth_gaps("policy_rate", {"inflation", "labour_market"}, ["inflation", "labour_market"])
    assert any("2 of 4" in g for g in gaps) and any("political or geopolitical" in g for g in gaps)
    assert dq.depth_gaps("policy_rate", {"inflation", "labour_market", "activity", "geopolitics"}, []) == []
    assert dq.depth_gaps("policy_rate", {"inflation", "labour_market", "activity", "policy_uncertainty"}, []) == []
    sports = dq.depth_gaps("sports_league", {"multi_season_strength", "market_prices"}, [])
    assert any("2 of 3" in g for g in sports) and not any("political" in g for g in sports)


def test_dimension_of_reads_other_family_names():
    assert dfam.dimension_of("other:geopolitical_risk") == "geopolitical"
    assert dfam.dimension_of("other:trade_commodities") == "industrial"
    assert dfam.dimension_of("other:global_spillovers") == "economic"
    assert dfam.dimension_of("policy_uncertainty") == "political" and dfam.dimension_of("regulation_finance") == "political"
    assert "regulation_finance" in dfam.family_keys("sports_league")
    # the earlier gate still names a missing dimension
    assert dfam.dimension_gaps("policy_rate", ["inflation", "activity"])[0][0] == "political"


def test_a_pass_with_unretrieved_families_no_longer_counts_them_as_researched():
    """368e2665 recorded 22 findings, 8 of them not retrieved; the family count the check reports omits those families."""
    def tool(name, **kw):
        return {"kind": "tool", "tool": name, "args": kw.pop("args", {}), "result": {"ok": True, **kw}}
    src = [tool("web_fetch", args={"url": f"https://example.org/{k}"}) for k in ("a", "b", "c", "d", "e", "f")]
    findings = [dict(F("monetary_policy", "RBA cash rate target 4.85% from 3 November 2026"), evidence="https://example.org/a"),
                dict(F("inflation", "trimmed mean 3.8% year-ended Sep 2026"), evidence="https://example.org/b"),
                dict(F("labour_market", "unemployment 4.9% Oct 2026"), evidence="https://example.org/c"),
                dict(F("activity", "IMF WEO October 2026: GDP 1.8% in 2026"), evidence="https://example.org/d"),
                dict(F("fiscal_policy", "Budget 2026-27 balance not retrieved from official sources"), evidence="https://example.org/e"),
                dict(F("commodities_energy", "Brent not downloaded"), evidence="https://example.org/f")]
    rec = tool("driver_map", args={"action": "record", "findings": findings, "domain": "policy_rate"}, coverage={})
    pack = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True, "files": ["out/f.png (1 KB)"],
                                                                              "forecast": {"point": [1.0, 2.0]}},
            "full": {"forecast": {"point": [1.0, 2.0], "quantiles": {"0.1": [0.0, 1.0], "0.9": [2.0, 3.0]}}}}
    c = pq.check_fundamentals(src + [pack, rec], "RBA cash rate forecast for the next 5 years")
    assert not c["ok"]
    assert "researched with traced evidence: 4 of 5" in c["detail"]
    assert "political or geopolitical driver with a dated figure" in c["detail"]


# ------------------------------------------------------------------------------------------------------- scenarios
def test_scenario_depth_counts_judgement_probabilities_without_an_outside_view():
    h = hist(GOLD)
    d = dq.scenario_depth(h)
    assert d["n"] == 3 and d["sources"] == {"market": 0, "model": 1, "judgement": 2}
    assert len(d["judgement_without_base_rate"]) == 2
    c = dq.check_scenario_depth(h)
    assert not c["ok"] and c["severity"] == "warn" and "2 of 3" in c["detail"]
    h2 = copy.deepcopy(h)
    for s in h2[-1]["args"]["scenarios"]:
        if s["probability_source"] == "judgement":
            s["why"] = "base rate: escalation months in 118 of 533 months read; this case differs because the truce expires"
    assert dq.check_scenario_depth(h2)["ok"]
    assert dq.check_scenario_depth([]) is None


# ------------------------------------------------------------------------------------------------------ the block
def test_the_view_block_holds_grades_outside_view_and_dated_events_from_stored_reads_only():
    h = hist(GOLD)
    block = dq.view_block(h, "gold")
    assert block.startswith(dq.HEADER)
    assert "| real rates | economic | tested: no effect on the centre | driver scan, DFII10: no evidence (MASE gain -2.3%" in block
    assert "| us dollar | economic | tested: harmful |" in block
    assert "59th percentile of ten years, regime mid" in block
    assert "118 of 533 labelled months (22.1%)" in block and "NFCI model's reading now is 11.7%" in block
    assert "2026-12-09 FOMC decision, 2026-12-09 [official]" in block and "2027-01-10 US-China tariff truce" in block
    assert "Scenario probabilities: 0 read from a market, 1 from a model, 2 judgement (judgement weight 18%)" in block
    # every decimal figure in the block is a stored one (rounded, or a stored share written as a percentage): none is typed
    import re
    stored = [float(x) for x in re.findall(r"-?\d+\.\d+|-?\d+", json.dumps(h))]
    allowed = stored + [100 * x for x in stored]
    for num in re.findall(r"\d+\.\d+", block):
        assert any(abs(abs(float(num)) - abs(x)) <= 0.051 for x in allowed), num
    assert dq.view_block([], "gold") == ""


def test_the_checks_are_replay_stable_and_do_not_mutate_the_history():
    h = hist(GOLD)
    before = json.dumps(h, sort_keys=True)
    text = "\n".join(lines(GOLD))
    a = (dq.check_driver_test_claims(text, h), dq.check_risk_readings(text, h), dq.view_block(h), dq.fix_driver_test_claims(text, h))
    b = (dq.check_driver_test_claims(text, h), dq.check_risk_readings(text, h), dq.view_block(h), dq.fix_driver_test_claims(text, h))
    assert a == b and json.dumps(h, sort_keys=True) == before


# ------------------------------------------------------------------------------------- wiring into the finish pipeline
def test_the_new_checks_are_in_the_prediction_checks_and_the_mechanical_fixes():
    h, text = hist(GOLD), "\n".join(lines(GOLD))
    names = {c["name"] for c in pq.prediction_checks(h, "gold price forecast", text)}
    assert {"driver_claims_match_scan", "risk_readings_match", "scenario_depth"} <= names
    assert {"driver_claims_match_scan", "risk_readings_match", "release_figures_match_calendar"} <= goal.MECHANICAL_FIXES
    assert {"driver_claims_match_scan", "risk_readings_match", "release_figures_match_calendar"} <= goal.ANSWER_SCOPED
    claims = [{"name": "driver_claims_match_scan"}, {"name": "risk_readings_match"}]
    fixed = goal._mechanical_fixes(text, h, claims)
    assert dq.check_driver_test_claims(fixed, h)["ok"] and dq.check_risk_readings(fixed, h)["ok"]


def test_the_composer_prompt_asks_for_the_validity_fields():
    from prophet_agent import prompts
    text = prompts.current("composer").text
    assert prompts.current("composer").version == "composer.v13"
    for phrase in ("stored driver scan", "outside view before a judgement", "what would change the view", "percentile and regime"):
        assert phrase in text, phrase


def test_driver_map_keeps_the_optional_validity_fields():
    from prophet_agent.tools import fundamentals_tool as ft
    got = ft._findings([{"family": "inflation", "signal": "trimmed mean 3.8% Sep 2026", "kind": "researched", "direction": "up",
                         "effect": "keeps the bank restrictive", "evidence": "https://www.rba.gov.au/x",
                         "magnitude": "+0.25 pp per 0.5 pp of trimmed mean", "lag": "2 quarters",
                         "counter": "wages 3.5% below 4%", "trigger": "ABS CPI 2027-01-28 below 3.5%"}], "policy_rate")
    assert got[0]["lag"] == "2 quarters" and got[0]["trigger"].startswith("ABS CPI")
    plain = ft._findings([{"family": "inflation", "signal": "s", "kind": "researched", "evidence": "https://www.rba.gov.au/x"}], "policy_rate")
    assert set(plain[0]) == {"family", "signal", "kind", "direction", "effect", "evidence"}


def test_a_series_reading_traced_to_a_file_or_an_explained_difference_is_not_a_wrong_release_figure():
    """Round 20261211-015003 (AURATE): the series' last monthly value 4.83% was refused against the 4.85% decision."""
    h = hist("aurate_368e2665")
    series = ("- 436 monthly observations of the RBA cash rate target (FIRMMCRT) from August 1990 to November 2026, latest "
              "4.83% on 2026-11-30 [`out/series.json > series > value`].")
    assert dq.check_release_figures(series, h)["ok"] and dq.fix_release_figures(series, h) == series
    plain = "The RBA cash rate was 4.83% in November 2026."
    assert not dq.check_release_figures(plain, h)["ok"]                         # untraced and unexplained: still refused
    note = ("Series grain is monthly; the RBA decision on 2026-11-03 raised the target to 4.85% (calendar), while the "
            "FIRMMCRT series shows 4.83% on 2026-11-30.")
    assert dq.check_release_figures(plain + "\n" + note, h)["ok"]
    assert not dq.check_release_figures(plain + "\nThe cash rate was 4.85% in November 2026.", h)["ok"]   # no explanation
