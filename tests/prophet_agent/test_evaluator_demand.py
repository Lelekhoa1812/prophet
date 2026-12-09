"""An evaluator refusal that demands what the harness check already accepted does not stand (round 20261201-190738, SPX)."""
from __future__ import annotations

from prophet_agent.runtime import goal, prediction_quality


import pytest as _pytest_relabel


@_pytest_relabel.fixture(autouse=True)
def _legacy_relabel(monkeypatch):
    """These tests pin the relabel path, kept behind MARKET_LABEL_STRICT (owner decision 2026-12-09 turned it off)."""
    from prophet_agent.runtime import prediction_quality
    monkeypatch.setattr(prediction_quality, "MARKET_LABEL_STRICT", False)


SPX_REASON = ("The evaluation requires a completed driver map with quantified, tested covariates for the equity_index domain "
              "(fundamentals_covered). Step 33 called driver_map record but the evidence does not show the driver map was "
              "accepted as satisfying this check.")


def _check(ok: bool):
    return lambda history, goal_text="": {"name": "fundamentals_covered", "ok": ok, "severity": "block", "detail": "x"}


def test_a_driver_map_demand_the_check_accepts_is_misapplied(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_fundamentals", _check(True))
    assert goal.fundamentals_demand_misapplied(SPX_REASON, [], "forecast the S&P 500")


def test_a_driver_map_demand_the_check_rejects_stands(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_fundamentals", _check(False))
    assert not goal.fundamentals_demand_misapplied(SPX_REASON, [], "forecast the S&P 500")


def test_a_refusal_that_names_another_gap_stands(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_fundamentals", _check(True))
    reason = SPX_REASON + " The forecast was also not produced at monthly grain."
    assert not goal.fundamentals_demand_misapplied(reason, [], "forecast the S&P 500")
    assert not goal.fundamentals_demand_misapplied("the band is wrong", [], "forecast the S&P 500")


def test_a_check_that_cannot_run_never_overrides(monkeypatch):
    def boom(history, goal_text=""):
        raise RuntimeError("x")
    monkeypatch.setattr(prediction_quality, "check_fundamentals", boom)
    assert not goal.fundamentals_demand_misapplied(SPX_REASON, [], "forecast the S&P 500")


def test_an_n_colon_tool_citation_names_the_call_even_when_the_number_is_off():
    history = [
        {"kind": "tool", "tool": "sandbox_python", "result": {"ok": True}},
        {"kind": "tool", "tool": "recession_probability", "result": {"probability": 0.109, "usable": True}},
        {"kind": "tool", "tool": "market_benchmark", "result": {"ok": True}},
    ]
    cited = prediction_quality._cited_calls("12:recession_probability (NFCI model 10.9%)", history)
    assert [c["tool"] for c in cited] == ["recession_probability"]
    assert prediction_quality._cited_calls("12:nothing_called (x)", history) == []


def test_the_league_backtest_sentence_is_written_from_the_stored_result():
    summary = [{"cut": c, "mae": m, "model": "history_market", "seasons": 5} for c, m in ((8, 8.16), (16, 7.29))]
    paired = [{"against": a, "cut": 16, "mae_gain_pct": 5.0, "seasons": 5, "wins": w}
              for a, w in (("last_season", 5), ("goals_only", 4), ("pace", 3))]
    history = [{"kind": "tool", "tool": "league_backtest", "result": {"ok": True},
                "full": {"summary": summary, "paired": paired}}]
    text = prediction_quality.add_stated_sentences("The table is below.", history, {"league_backtest_stated"})
    assert "7.29" in text and "after matchday 16" in text
    assert "last season's points in 5 of 5 seasons" in text and "goals-only rating in 4 of 5 seasons" in text
    assert prediction_quality.check_league_backtest_stated(text, history)["ok"]


def test_a_model_label_without_the_recession_model_is_relabelled_judgement():
    scen = [{"name": "Geopolitical escalation", "probability": 0.25, "probability_source": "model",
             "evidence": "risk_regime step 21 (GPR 90th percentile)"},
            {"name": "Fed cuts", "probability": 0.35, "probability_source": "market", "evidence": "prediction_markets step 10"}]
    history = [{"kind": "tool", "tool": "scenario_forecast", "args": {"pack": "p", "scenarios": scen}, "result": {"ok": True}}]
    fixed = prediction_quality.model_probability_fix(history)
    assert fixed is not None
    assert [x["probability_source"] for x in fixed["scenarios"]] == ["judgement", "market"]
    assert scen[0]["probability_source"] == "model"          # the stored arguments are not edited in place


VN_REASON = ("The written answer still describes the centre line as a 'TimesFM + naive combination' and says 'the combination was "
             "not adopted; the centre line is the naive rule's level at 2.218%' - these two statements contradict each other.")


def test_a_refusal_quoting_text_the_answer_lacks_describes_another_draft():
    answer = "The centre line is a level at 2.218% because the history shows no repeating pattern."
    assert goal.refusal_quotes_absent(VN_REASON, answer)


def test_a_refusal_quoting_the_answer_stands():
    answer = "The centre line is the TimesFM + naive combination, and the combination was not adopted; the centre line is " \
             "the naive rule's level at 2.218%."
    assert not goal.refusal_quotes_absent(VN_REASON, answer)
    assert not goal.refusal_quotes_absent("the band is wrong and nothing is quoted", answer)


def test_a_quoted_demand_is_not_a_claim_about_the_answer():
    reason = "The answer must state 'the centre line is a level because the history shows no pattern' and does not."
    assert not goal.refusal_quotes_absent(reason, "The forecast is 2.2%.")


def test_a_figure_written_before_its_label_is_not_the_previous_labels_price():
    from prophet_agent.runtime import contracts
    ev = {"kind": "tool", "tool": "prediction_markets", "result": {"as_of": "2026-12-01", "events": [
        {"ends": "2026-12-09", "markets": [{"label": "No change", "yes": 0.983}, {"label": "25 bp hike", "yes": 0.017}]}]}}
    text = ("The prediction markets price the December 2026 decision at 98.3% no change, 1.7% for a 25 bp hike, and 0% for a "
            "cut.")
    assert contracts._figure_precedes("price the decision at 98.3% ")
    assert not contracts._figure_precedes("price the decision at ")
    # whatever the stored shape, the repair never rewrites the hike's 1.7% into the no-change price
    assert "1.7%" in contracts.fix_market_quotes(text, [ev])


def test_a_finding_kind_that_names_a_known_kind_is_read_as_it():
    from prophet_agent.tools import fundamentals_tool as ft
    base = {"family": "risk", "signal": "NFCI recession probability 10.9%", "direction": "down", "evidence": "recession_probability step 5"}
    out = ft._findings([{**base, "kind": "model"}, {**base, "kind": "measured"}, {**base, "kind": "market"}], "equity_index")
    assert [f["kind"] for f in out] == ["researched", "tested", "benchmark"]
    import pytest
    with pytest.raises(ValueError):
        ft._findings([{**base, "kind": "vibes"}], "equity_index")


def test_citation_numbers_are_not_a_latest_value():
    """Round 20261201-233308 (AUUNEMP): [8,9,10] after "latest values" was read as the latest value 8."""
    from prophet_agent.runtime import contracts
    fc = [{"kind": "tool", "tool": "timesfm_forecast",
           "result": {"point": [1.0], "last_observed": {"date": "2026-10-01", "value": 4.864833}}}]
    text = "Other drivers lacked tier-1 latest values `a4`, `a6`, `a7` [8,9,10]."
    assert contracts._latest_and_end(text, fc) == []
    assert contracts._latest_and_end("- Latest observed value: **4.1%** (October 2026) [8].", fc)


def test_a_sentence_about_labelling_simulated_figures_is_not_a_substitute():
    """Round 20261201-233308 (EPL): "simulated figures are labelled as such" blocked an answer that kept played results apart."""
    from prophet_agent.runtime.contracts import check_answer_real_series
    goal = "Research who can win the English Premier League in 2026/27 and forecast the points path."
    assert check_answer_real_series("Observed standings come from the results file; simulated figures are labelled as such.",
                                    goal) is None
    assert check_answer_real_series("We used simulated figures for the standings.", goal) is not None


def test_bank_bill_rates_are_not_prediction_market_prices():
    """Round 20261202-004654 (AURATE): rates from market_benchmark were read as a prediction market's prices."""
    from prophet_agent.runtime import contracts
    text = ("- *Market prices shallow cuts within 3 months* - confirmed by bank-bill implied forwards (1m 4.705%, 3m 4.72%, "
            "6m 4.87% as of 2026-11-30 [`market_benchmark step 5`]).")
    assert contracts._market_sentence_percents(text, {"x": [0.98, 0.795]}) == []
    assert contracts._market_sentence_percents("Prediction markets price a December hike at 12%.", {"x": [0.98]})


def test_a_bound_or_a_denied_break_is_not_a_dated_shift():
    """Round 20261202-020040 (AUUNEMP): "structural breaks after October 2026 are not captured" placed a shift in 2026."""
    from prophet_agent.runtime import grounding
    assert grounding.claimed_shift_dates("Calibration assumes past windows hold; structural breaks after October 2026 are not captured.") == []
    assert grounding.claimed_shift_dates("The scan found a level shift in 2021.")


def test_record_keeps_findings_when_scenario_odds_exceed_one():
    """Round 20261202-020040 (EPL): one record call was refused four times for scenario odds of 1.35 and the map was never made."""
    from prophet_agent.tools import fundamentals_tool as ft
    dropped: list = []
    kept = ft._scenario_notes([{"name": "Saka returns early", "probability": 0.3, "impact": "+2 pts"},
                               {"name": "Rodri absent all season", "probability": 0.9, "impact": "-6 pts"},
                               {"name": "Liverpool injury crisis", "probability": 0.15, "impact": "-5 pts"}], dropped)
    assert [s["name"] for s in kept] == ["Saka returns early", "Liverpool injury crisis"]
    assert [s["name"] for s in dropped] == ["Rodri absent all season"]


def test_an_outlier_value_in_a_named_period_is_not_a_share():
    """Round 20261202-045600 (VNUNEMP): "The single outlier is 2020-Q1 (2.3447%)" is a value, not an outlier share."""
    from prophet_agent.runtime import contracts
    ok = "The single outlier is 2020-Q1 (2.3447%), the first observation."
    obs = [{"kind": "tool", "tool": "driver_scan", "result": {"outlier_share": 0.013}}]
    assert contracts._named_measures("Outliers are 2.3% of points.", obs, None)
    assert contracts._named_measures(ok, obs, None) == []


def test_decide_resolves_an_unknown_id_to_the_one_finding_of_its_family(tmp_path, monkeypatch, capsys):
    """Round 20261202-045600 (GOLD): 'censoring.repeated_values' was decided; the scan's id was 'censoring.plateau'."""
    import json
    from prophet_agent.sandbox import prophet_stats as ps
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "scan.json").write_text(json.dumps({"findings": [
        {"id": "censoring.plateau", "severity": "major", "scope": "all", "evidence": {"floor": 35.0}},
        {"id": "outliers.share", "severity": "major", "scope": "all", "evidence": {}}]}))
    monkeypatch.chdir(tmp_path)
    led = ps.Ledger()
    led.decide("censoring.repeated_values", "The plateau is a real floor.")
    assert led.entries[0]["finding"] == "censoring.repeated_values"
    assert led.entries[1]["finding"].startswith("censoring.plateau") and led.entries[1]["decision"] == "The plateau is a real floor."
    led.decide("coverage.gaps", "none")
    assert len(led.entries) == 3 and led.entries[2]["finding"] == "coverage.gaps"


def test_a_model_figure_in_its_own_table_cell_is_not_a_market_price():
    """Round 20261202-055502 (SPX): "NFCI 12-month probability 10.9%; prediction markets show a low recession risk" was read as a price."""
    from prophet_agent.runtime import contracts
    text = ("| Recession risk (NFCI, prediction markets) | Researched | Scenario | NFCI 12-month probability 10.9%; "
            "prediction markets show a low recession risk |")
    assert contracts._market_sentence_percents(text, {"x": [0.96, 0.94]}) == []
    assert contracts._market_sentence_percents("Prediction markets price a US recession at 22%.", {"x": [0.96]})


def test_another_indexs_value_on_the_last_day_is_not_the_latest_value():
    """Round 20261202-080205 (SPX): "VIX, the CBOE Volatility Index, was 21.96 on 2026-11-30" was read as the S&P 500's last value."""
    from prophet_agent.runtime import contracts
    fc = [{"kind": "tool", "tool": "timesfm_forecast",
           "result": {"point": [1.0], "last_observed": {"date": "2026-11-30", "value": 7390.2}}}]
    text = "VIX, the CBOE Volatility Index (30-day implied volatility), was 21.96 on 2026-11-30 [8]."
    assert contracts._latest_and_end(text, fc) == []
    assert contracts._latest_and_end("The index closed at 7,000 on 2026-11-30.", fc)


def test_a_monthly_table_the_code_appends_is_not_a_gap(monkeypatch):
    """Round 20261202-090056 (VNUNEMP): three refusals for a monthly table "not present" in a draft the code later completes."""
    from prophet_agent.runtime import goal, monthly_path
    reason = ("The goal asks for a month-by-month forecast. The evidence shows a quarterly forecast, but the monthly table in the "
              "written answer is not present in any tool output file.")
    monkeypatch.setattr(monthly_path, "derived_markdown", lambda h, g="": "| Month |")
    assert goal.monthly_demand_misapplied(reason, [], "month by month")
    assert not goal.monthly_demand_misapplied(reason + " The backtest is missing.", [], "month by month")
    monkeypatch.setattr(monthly_path, "derived_markdown", lambda h, g="": "")
    assert not goal.monthly_demand_misapplied(reason, [], "month by month")


def test_a_simulation_history_from_a_named_public_source_is_not_invented_data():
    """Round 20261202-095821 (EPL): "The simulation history uses earlier seasons from football-data.co.uk" was read as made-up data."""
    from prophet_agent.runtime.contracts import check_answer_real_series
    goal = "Research who can win the English Premier League in 2026/27 and forecast the points path."
    assert check_answer_real_series("The simulation history uses earlier Premier League seasons from football-data.co.uk.", goal) is None
    assert check_answer_real_series("We used simulated data for the standings.", goal) is not None


def test_a_ledger_decision_written_under_another_keyword_is_the_decision():
    """Round 20261202-164831 (GOLD): led.decide(id, rationale='...') raised a TypeError and the answer finished partial."""
    import pytest
    from prophet_agent.sandbox import prophet_stats as ps
    led = ps.Ledger()
    led.decide("schema.bad_frequency", rationale="The series is monthly; the stored frequency label is wrong.")
    led.decide("coverage.gaps", why="none")
    led.decide("outliers.share", "kept as real prices")
    decisions = [e["decision"] for e in led.to_dict()]
    assert decisions == ["The series is monthly; the stored frequency label is wrong.", "none", "kept as real prices"]
    led.decide("schema.other", decision="given by keyword")
    assert led.to_dict()[-1]["decision"] == "given by keyword"
    with pytest.raises(ValueError, match="decision as its second argument"):
        led.decide("schema.bad_frequency")
    with pytest.raises(TypeError, match="not stage="):
        led.decide("schema.bad_frequency", "x", stage="scan")


def test_a_change_in_points_in_a_quoted_release_is_not_the_latest_value():
    """Round 20261202-164831 (AUUNEMP): '... participation rate 66.7%, down 0.2 pts" - confirms the latest print' gave 0.2."""
    from prophet_agent.runtime import contracts
    fc = [{"kind": "tool", "tool": "timesfm_forecast",
           "result": {"point": [4.8], "last_observed": {"date": "2026-10-01", "value": 4.86483}}}]
    text = ('Labour force data say ("Unemployment rate 4.9% (seasonally adjusted), up 0.1 pts from September 2026; employment fell '
            '43,500; participation rate 66.7%, down 0.2 pts" \u2014 confirms the latest print and shows labour market easing).')
    assert contracts._latest_and_end(text, fc) == []
    assert contracts._latest_and_end("The latest value was 4.1% in October.", fc), "a level that is not the last value still blocks"


def test_a_probability_written_in_per_cent_matches_the_printed_fraction():
    """Round 20261203-045706 (AUUNEMP): "US recession (11.7 per cent probability)" against a printed probability of 0.117 was an
    unverified figure; only "11.7%" was read as a percentage."""
    from prophet_agent.runtime import grounding
    hist = [{"kind": "tool", "tool": "recession_probability", "result": {"models": {"NFCI": {"probability": 0.117}}}}]
    assert grounding.unverified("US recession (11.7 per cent probability).", hist, "") == []
    assert grounding.unverified("US recession probability is 11.7 percent.", hist, "") == []
    assert grounding.unverified("US recession probability is 12.9 per cent.", hist, "") == ["12.9 per cent"]


def test_the_base_case_probability_is_what_the_scenario_probabilities_leave():
    """Round 20261203-045706 (AUUNEMP): "Base case 43.3 %" under scenarios of 25, 20 and 11.7 per cent was an unverified figure."""
    from prophet_agent.runtime import grounding
    hist = [{"kind": "tool", "tool": "scenario_forecast", "result": {"ok": True},
             "args": {"scenarios": [{"name": "a", "probability": 0.25}, {"name": "b", "probability": 0.2},
                                    {"name": "c", "probability": 0.117}]}}]
    assert grounding.unverified("| Base case (no scenario) | **43.3 %** |", hist, "") == []
    assert grounding.unverified("| Base case (no scenario) | **44.3 %** |", hist, "") == ["44.3 %"]


def test_a_scenarios_own_shift_is_the_lead_s_input_and_traceable():
    """Round 20261203-111234 (GOLD): "Shift vs base +8%" and "-6%" were the scenario_forecast call's own shift_pct; the result prints
    prices, so 8% and 6% were listed as figures no tool printed."""
    from prophet_agent.runtime import grounding
    hist = [{"kind": "tool", "tool": "scenario_forecast", "result": {"ok": True, "scenarios": [{"name": "a", "last_shift": 363.9, "probability": 0.25},
                                                        {"name": "b", "last_shift": -210.0, "probability": 0.2}]},
             "args": {"scenarios": [{"name": "a", "probability": 0.25, "shift_pct": 8}, {"name": "b", "probability": 0.2, "shift_pct": -6}]}}]
    assert grounding.unverified("| Fed cuts faster | 25% | +8% |\n| Dollar rally | 20% | –6% |", hist, "") == []
    assert grounding.unverified("| Dollar rally | 20% | –7% |", hist, "") == ["-7%"]


def test_a_price_inside_the_bid_ask_and_a_comparator_after_below_are_not_misquoted_prices():
    # Round 20261203-221947: GOLD "(1.5-2.8%)" for a market at 2.7% (bid 2.5, ask 2.9); SPX "well below the 11.7% model probability".
    from prophet_agent.runtime import contracts
    stored = {"US recession by end of 2026?": [0.027], "Recession this year?": [0.015]}
    gold = "The prediction markets' recession probability (1.5–2.8%) is below the model's 11.7%."
    assert contracts._market_sentence_percents(gold, stored) != []
    assert contracts._market_sentence_percents(gold, stored, [(2.5, 2.9), (1.0, 2.0)]) == []
    spx = ("The market prices for a US recession by end-2026 and end-2027 are well below the 11.7% model probability used "
           "in the scenario blend.")
    assert contracts._market_sentence_percents(spx, stored) == []
    # a price outside every spread, and a market's own figure before the comparison, still block
    assert contracts._market_sentence_percents("Prediction markets price a US recession at 22%.", stored, [(2.5, 2.9)]) != []
    assert contracts._market_sentence_percents("Prediction markets price a US recession at 22%, well below the model.",
                                               stored, [(2.5, 2.9)]) != []


def test_a_simulation_that_blends_market_prices_is_not_invented_prices():
    """EPL round 20261204-073847: "simulation already blends market prices" blocked a finished answer as invented data."""
    from prophet_agent.runtime.contracts import check_answer_real_series
    goal = "Research who can win the English Premier League in 2026/27 and forecast the final table."
    ok = "City adapting post-Guardiola; simulation already blends market prices that reflect this uncertainty."
    assert check_answer_real_series(ok, goal) is None
    assert check_answer_real_series("The simulation uses bookmaker prices and Elo ratings as inputs.", goal) is None
    assert check_answer_real_series("We used simulated prices for the standings.", goal) is not None
    assert check_answer_real_series("The simulation prices stand in for the real series.", goal) is not None
