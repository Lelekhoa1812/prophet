"""Round 20261204-140733 (GOLD): the members check handed the answer a derived spread; the answer copied it and invented the other
member ends. Every figure below is synthetic."""
from prophet_agent.runtime import grounding, prediction_quality as pq


def _fc():
    return {"kind": "tool", "tool": "forecast_report", "args": {},
            "result": {"combination": {"weights": {"a": 0.3, "b": 0.3, "c": 0.4},
                                       "members_final_median": {"a": [3000.0, 3430.15], "b": [3000.0, 5001.38],
                                                                "c": [3000.0, 3860.28]}},
                       "forecast": {"quantiles": {"0.1": [3000.0, 3449.0], "0.5": [3000.0, 4326.0], "0.9": [3000.0, 5426.0]},
                                    "future_dates": ["2026-12-01", "2027-11-01"]}}}


def test_the_members_message_lists_every_stored_end_and_no_derived_spread():
    c = pq.check_members_stated("The centre ends at 4,326.", [_fc()])
    assert not c["ok"]
    assert "a 3,430" in c["detail"] and "c 3,860" in c["detail"] and "b 5,001" in c["detail"]
    assert "1,571" not in c["detail"]


def test_the_distance_between_the_highest_and_lowest_member_end_is_not_an_unverified_figure():
    answer = "The members end 1,571 apart, from 3,430 to 5,001."
    assert grounding.unverified(answer, [_fc()], "forecast gold") == []
    assert "1,600" in grounding.unverified("The members end 1,600 apart.", [_fc()], "forecast gold")


def test_the_market_paragraph_rescaled_to_the_series_level_is_not_an_unverified_figure():
    """Round 20261204-183655 (GOLD): market_benchmark was called at level 15,646 (not gold's); the harness's own paragraph rescaled the
    range to the series' last value and the rescaled figures were held as unverified. Every figure here is synthetic."""
    from prophet_agent.runtime import prediction_quality as pq
    months = [f"2027-{k:02d}-28" for k in range(1, 13)]
    fc = {"point": [4000.0] * 12, "quantiles": {"0.1": [3400.0] * 12, "0.5": [4000.0] * 12, "0.9": [4700.0] * 12},
          "last_observed": {"date": "2026-11-01", "value": 4000.0}, "future_dates": months}
    pack = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True}, "full": {"forecast": fc}}
    bench = {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "gvz", "level": 16000.0},
             "result": {"ok": True, "kind": "gvz", "implied_vol_pct": 28.0, "long_run_median_pct": 17.5, "as_of": "2026-12-02",
                        "source_url": "https://example.org/gvz", "level": 16000.0, "what": "implied volatility of gold options",
                        "implied_range": [{"months": 12, "vol_pct": 21.0, "q10": 11900.0, "q90": 20500.0, "width_log": 0.54}]}}
    hist = [pack, bench]
    para = pq.market_sentence(hist)
    assert "2,975" in para and "5,125" in para                    # 11,900 and 20,500 scaled by 4,000 / 16,000
    assert grounding.unverified("The options market's range is 2,975 to 5,125.", hist, "forecast gold") == []
    assert "2,000" in grounding.unverified("The options market's range is 2,000 to 5,125.", hist, "forecast gold")


def test_a_central_bank_buying_row_in_tonnes_written_t_is_not_a_total_of_the_price():
    """Round 20261204-200818 (GOLD): '321 t (total est.)' in a research row blocked the answer on answer_total_withheld."""
    row = "| Central bank buying | WGC quarterly net purchases | Q3 2026: 321 t (total est.); Jan-Sep: 675 t (+6% YoY) | Researched |"
    assert grounding.claimed_totals(row) == []
    assert grounding.claimed_totals("The total over the horizon is 52,000 dollars.") != []


def test_the_label_of_a_range_is_not_a_teams_probability_and_the_repair_names_the_stored_settings():
    """Round 20261204-210500 (EPL): '(10-90% 73-89)' gave '90%' for Arsenal; and 'half-life 180 days' (stored: 365) stayed through the
    repair. Synthetic simulation."""
    from prophet_agent.runtime import contracts, goal
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"ok": True},
           "full": {"teams": [{"team": "Arsenal", "title": 0.703, "top4": 0.992, "relegation": 0.0}],
                    "settings": {"half_life_days": 365.0, "market_weight": 1.0, "xg_weight": 1.0, "prior_sd": 0.5}}}
    ok = "- **Arsenal**: expected final **81.2** points (10-90% 73-89); title probability **70.3%**; top-four **99.2%**"
    assert contracts._team_probabilities(ok, [sim]) == []
    bad = "- **Arsenal**: title probability **90%**"
    assert contracts._team_probabilities(bad, [sim]) != []
    hint = pq.setting_hint([sim], ["180"])
    assert "half life days 365" in hint and "market weight 1" in hint
    assert pq.setting_hint([sim], []) == "" and pq.setting_hint([], ["180"]) == ""
    assert "half life days 365" in goal._repair_messages("g", [sim], goal.Memo(), "half-life 180 days", ["180"])[1]["content"]
