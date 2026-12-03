"""Round 20261130-153905 repairs: a composer-typed monthly table is dropped for the code-written one; the members sentence
carries no derived figures."""
from prophet_agent.runtime import monthly_path as mp
from prophet_agent.runtime import prediction_quality as pq

TYPED = """# Answer

The forecast is flat.

### Monthly table (derived from quarterly forecast)
*Each month carries its quarter's median.*

| Month | Median (%) | 10% (%) | 90% (%) |
|-------|------------|---------|---------|
| 2026-10 | 2.205 | 2.120 | 2.407 |
| 2027-01 | 2.203 | 2.098 | 2.432 |
| 2027-02 | 2.203 | 2.098 | 2.432 |

---

## Not settled
Something.
"""


def test_typed_month_table_and_its_heading_are_dropped_and_the_rest_kept():
    out = mp.strip_month_tables(TYPED)
    assert "2.098" not in out and "Monthly table" not in out and "Each month carries" not in out
    assert "The forecast is flat." in out and "## Not settled" in out and "Something." in out


def test_other_tables_and_the_code_table_survive():
    other = "| Quarter | Median |\n|---|---|\n| 2026-Q4 | 2.20 |\n| 2027-Q1 | 2.19 |\n| 2027-Q2 | 2.19 |\n"
    assert mp.strip_month_tables(other) == other
    code = mp.HEADER + ": x\n\n| Month | Quarter | Median | 10-90 range |\n|---|---|---|---|\n" + "".join(
        f"| 2027-0{k} | 2027-Q1 | 2.19 | 2.03 to 2.59 |\n" for k in (1, 2, 3))
    assert "2.03 to 2.59" in mp.strip_month_tables(code)


def test_two_row_month_table_is_kept():
    two = "| Month | v |\n|---|---|\n| 2026-10 | 1 |\n| 2026-11 | 2 |\n"
    assert mp.strip_month_tables(two) == two


def _fr(ends, lo, hi):
    members = {k: [v] for k, v in ends.items()}
    return {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {
        "ok": True, "combination": {"members_final_median": members, "weights": {k: 0.2 for k in ends}},
        "forecast": {"quantiles": {"0.1": [lo], "0.9": [hi], "0.5": [(lo + hi) / 2]}, "future_dates": ["2031-11-30"]}}}


def test_members_sentence_has_no_derived_spread_or_share():
    hist = [_fr({"a": 2.55, "b": 5.2, "c": 9.5}, 1.7, 7.6)]
    ms = pq.members_spread(hist)
    assert ms is not None and ms["spread"] > ms["width"]
    names = {"members_stated"}
    text = pq.stated_sentences(hist, names) if hasattr(pq, "stated_sentences") else None
    if text is not None:
        joined = " ".join(text) if isinstance(text, list) else str(text)
        assert "% of the band" not in joined and "Their spread" not in joined
        assert "wider than the band" in joined


def test_total_probability_and_an_unclosed_source_quote_are_not_totals_of_the_measure():
    from prophet_agent.runtime import grounding as g
    assert g.claimed_totals("The scenario layer (four judged scenarios, total probability 1.0) widens the band.") == []
    assert g.claimed_totals('- **CRFB (crfb.org, 25 Nov 2026):** "Total impact of tariffs since January 2025: '
                            '+$2.2 trillion (conditional on permanence)') == []
    assert g.claimed_totals('ABS says "Total dwelling approvals rise 5.1% in September" today.') == []
    assert g.claimed_totals("The total over the 12 months is 5,400 dollars.")        # a real total still counts


def test_lanes_that_found_nothing_are_pinned_for_the_evaluator():
    from prophet_agent.runtime import goal
    hist = [
        {"kind": "subagent", "name": "Market prices and outright", "status": "checkpoint",
         "answer": "No usable outright odds tables were retrieved. All targeted domains returned bot checks."},
        {"kind": "subagent", "name": "Strength", "status": "met", "answer": "No usable table needed; computed."},
        {"kind": "subagent", "name": "Injuries", "status": "partial", "answer": "Confirmed injury lists were not found."},
        {"kind": "subagent", "name": "xG", "status": "checkpoint", "answer": "Computed the xG table for all 20 clubs."},
    ]
    gaps = dict(goal.lane_gaps(hist))
    assert set(gaps) == {"Market prices and outright", "Injuries"}
    pin = goal._lane_gaps_pin(hist)
    assert "Do not return not_met" in pin and "Market prices and outright" in pin and "Strength" not in pin
    assert goal._lane_gaps_pin([]) == ""


def _combo(gains):
    return {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True, "combination": {"gains": gains}}}


def test_overclaim_over_any_single_method_is_caught_and_dropped():
    """Round 20261130-163155 (AURATE): "adopted because it improved on any single method" while the best single candidate won."""
    hist = [_combo({"vs_equal_wis_pct": 0.5, "vs_best_so_far_wis_pct": 1.0, "vs_best_single_wis_pct": -3.48,
                    "best_single": "mean_reversion"})]
    answer = ("Findings.\n- The combination forecast (weights: a 15%, b 14%) was adopted because it improved on any single "
              "method.\n- Seven methods were backtested.\n")
    c = pq.check_combination_claims(answer, hist)
    assert c["ok"] is False and "-3.48%" in c["detail"]
    fixed = pq.drop_combination_claims(answer, hist)
    assert "improved on any single" not in fixed and "Seven methods were backtested." in fixed
    assert pq.check_combination_claims(fixed, hist)["ok"] is True
    assert "\n-\n" not in fixed and not fixed.rstrip().endswith("-")


def test_an_honest_comparison_is_kept():
    hist = [_combo({"vs_equal_wis_pct": 0.5, "vs_best_so_far_wis_pct": 1.0, "vs_best_single_wis_pct": -3.48,
                    "best_single": "mean_reversion"})]
    ok = "The combination did worse than the best single method, mean reversion, by 3.5% on the backtest."
    assert pq.check_combination_claims(ok, hist)["ok"] is True
    assert pq.drop_combination_claims(ok, hist) == ok
    assert pq.check_combination_claims("x", [{"kind": "tool", "tool": "notes", "result": {}}]) is None


def test_derived_lift_clause_is_dropped_after_scenario_forecast():
    from prophet_agent.runtime import prediction_quality as pq
    hist = [{"kind": "tool", "tool": "scenario_forecast", "result": {"end": {"median": 4670.2}}, "args": {}}]
    text = "- Weighted scenario shift at month 12: **+$114** (lifting the centre from ~$4,556 to $4,670).\n- Next line."
    out = pq.drop_derived_lift(text, hist)
    assert "4,556" not in out and "+$114" in out and "Next line." in out
    assert pq.drop_derived_lift(text, []) == text


def test_league_pin_tells_the_evaluator_what_code_writes():
    from prophet_agent.runtime import goal
    hist = [{"kind": "tool", "tool": "simulate_season", "full": {"teams": [{"team": "A"}], "settings": {"n_played": 110},
                                                                 "points_paths": {}}}]
    pin = goal._league_pin(hist)
    assert "110 results" in pin and "points path" in pin
    assert goal._league_pin([]) == ""


def test_a_source_reference_column_label_is_not_a_figure():
    from prophet_agent.runtime import grounding
    text = "Last value **$4,105** [`world_bank_pink_sheet > Gold, 99.5% ($/troy oz)`]."
    assert "99.5" not in " ".join(grounding.figures(text))
    assert "4,105" in " ".join(grounding.figures(text))


def test_the_missing_scenarios_item_carries_the_call_to_make():
    from prophet_agent.runtime import prediction_quality as pq
    flat = [{"kind": "tool", "tool": "forecast_report", "result": {"run_id": "a" * 32, "forecast": {}}},
            {"kind": "tool", "tool": "driver_map", "args": {"action": "record", "scenarios": [
                {"name": "US recession", "probability": 0.109, "probability_source": "model", "evidence": "recession_probability step 5"}]},
             "result": {}}]
    out = pq._scenario_skeleton(flat)
    assert "scenario_forecast" in out and "a" * 32 in out and "0.109" in out and "recession_probability step 5" in out
    assert pq._scenario_skeleton([]) == ""


def test_the_complement_of_a_printed_probability_is_not_a_new_figure():
    from prophet_agent.runtime import grounding
    hist = [{"kind": "tool", "tool": "scenario_forecast", "result": {"base_case_probability": 0.39}}]
    assert grounding.unverified("The scenarios together carry 0.61 and the base case 0.39.", hist, "") == []
    assert grounding.unverified("The scenarios together carry 0.62.", hist, "") == ["0.62"]


def test_a_total_return_in_an_outside_note_is_not_a_total_of_the_horizon():
    """Round 20261130-232113 (SPX): 'an 18% total return projection' held the answer partial."""
    from prophet_agent.runtime import grounding
    text = ('Goldman Sachs Research (2026-11-21) sees an index level of 8,700 points by end-2027, an 18% total return projection '
            'above the forecast median.')
    assert grounding.claimed_totals(text) == []
    assert grounding.claimed_totals("The total over the horizon is 91,000 points.")


def test_a_hyphenated_total_return_index_is_not_a_total_of_the_horizon():
    """Round 20261202-190732 (SPX): 'not the official S&P 500 total-return index' held the answer partial (answer_total_withheld)."""
    from prophet_agent.runtime import grounding
    text = "The series is a monthly average of daily closes (Shiller/FRED splice), not the official S&P 500 total-return index."
    assert grounding.claimed_totals(text) == []


def test_league_pin_puts_the_tables_before_the_evaluator():
    """Round 20261203-124258 (EPL): told in words that code appends the tables, the evaluator still refused the same finish six times
    for leaving them out. The tables themselves are in the pin now."""
    from prophet_agent.runtime import goal
    teams = [{"team": f"Club{i}", "current": i, "expected_final": 80.0 - i, "title": 0.05, "expected_position": float(i)}
             for i in range(1, 13)]
    standings = [{"team": f"Club{i}", "position": i, "played": 12, "won": 5, "drawn": 3, "lost": 4, "goals_for": 15,
                  "goals_against": 12, "goal_difference": 3, "points": 18} for i in range(1, 13)]
    hist = [{"kind": "tool", "tool": "simulate_season", "full": {"teams": teams, "standings": standings,
                                                                 "settings": {"n_played": 72}}}]
    pin = goal._league_pin(hist)
    assert "| 1 | Club1 |" in pin and "Simulated final table" in pin and "Observed table" in pin
