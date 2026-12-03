"""Repairs from the audit of panel round 20261129-185831, the first round on the round 163137 repairs.

Every series, table, season and file here is synthetic and built in the test; no figure is an observed result.
"""
import datetime as dt
import importlib

import numpy as np

from prophet_agent.forecast import price, rolling
from prophet_agent.opendata import store
from prophet_agent.runtime import goal, grounding, league_table
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.tools import report_tool, sports_tool

official_series_tool = importlib.import_module("prophet_agent.tools.official_series_tool")

TODAY = "2026-11-29"


def _named(checks, name):
    return next((c for c in checks if c["name"] == name), None)


def _history(horizon, last_date, step="monthly"):
    return [{"kind": "tool", "tool": "timesfm_forecast", "args": {"horizon": horizon},
             "result": {"point": [1.0] * horizon, "config": {"horizon": horizon, "series_step": step},
                        "last_observed": {"date": last_date, "value": 1.0}}}]


# ---------------------------------------------------------------- A: "the next 24 months" is 24 steps from last month


def test_a_a_month_dated_at_its_start_is_not_a_month_late():
    """AUUNEMP: October's figure is dated 2026-10-01; read on 29 November it was 59 days old and a 25th step was demanded."""
    goal_text = "Forecast it month by month over the next 2 years with a range."
    for last in ("2026-10-01", "2026-10-31"):
        checks = goal.horizon_checks(goal_text, _history(24, last), TODAY)
        assert _named(checks, "horizon_matches_request")["ok"] is True, last
        assert _named(goal.horizon_checks(goal_text, _history(25, last), TODAY), "horizon_matches_request")["ok"] is False
    # A month really missing (September is the last) still adds a step.
    assert _named(goal.horizon_checks(goal_text, _history(25, "2026-09-01"), TODAY), "horizon_matches_request")["ok"] is True
    # Quarterly: the third quarter read in the fourth is on time; the second quarter is one quarter short.
    assert _named(goal.horizon_checks(goal_text, _history(8, "2026-07-01", "quarterly"), TODAY),
                  "horizon_matches_request")["ok"] is True
    assert _named(goal.horizon_checks(goal_text, _history(9, "2026-04-01", "quarterly"), TODAY),
                  "horizon_matches_request")["ok"] is True


def test_a_the_raise_and_the_check_agree(monkeypatch):
    """GOLD ran 13 steps for "the next year" and AUUNEMP 25 for "the next 2 years"; the evaluator refused both."""
    dates = [f"{2000 + k // 12}-{k % 12 + 1:02d}-01" for k in range(322)]          # monthly, ends 2026-10-01
    monkeypatch.setattr(report_tool, "run_dates", lambda args, name: dates)
    named = [("x", [1.0 + 0.01 * k for k in range(322)])]
    for text, h in (("forecast it month by month over the next year", 12),
                    ("forecast it month by month over the next 2 years", 24)):
        same, note = report_tool._horizon_to_request({"horizon": h, "goal": text, "source": {"run_id": "x"}}, named,
                                                     today=dt.date(2026, 11, 29))
        assert same["horizon"] == h and note is None, text


# ---------------------------------------------------------------- B: "total" as a series dimension


def test_b_a_series_description_with_total_is_not_a_total_claim():
    line = ("- Source: ILOSTAT series UNE_DEA1_RT for Australia (monthly, seasonally adjusted, total, ages 15+), which "
            "mirrors the ABS Labour Force Survey.")
    assert grounding.claimed_totals(line) == []
    assert grounding.claimed_totals("Sales (total, 12,400 units) rise.") != []
    assert grounding.claimed_totals("The total over the next 24 months is 118.2 points.") != []


# ---------------------------------------------------------------- C: the market's range is the benchmark's


def _gold_history():
    pts = [4100 + 60 * k for k in range(12)]
    fc = {"point": pts, "quantiles": {"0.1": [p - 300 - 40 * k for k, p in enumerate(pts)],
                                      "0.5": pts, "0.9": [p + 300 + 60 * k for k, p in enumerate(pts)]},
          "future_dates": [f"{2026 + (10 + k) // 12}-{(10 + k) % 12 + 1:02d}-01" for k in range(12)],
          "last_observed": {"date": "2026-10-01", "value": 4100}}
    bench = {"kind": "gvz", "implied_range": [{"months": 1, "q10": 3621.45, "q90": 4653.11},
                                              {"months": 12, "q10": 3029.18, "q90": 5562.90}]}
    return [{"kind": "tool", "tool": "market_benchmark", "args": {}, "result": bench},
            {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True}, "full": {"forecast": fc}}]


def test_c_a_market_range_worked_out_by_the_composer_is_refused_and_replaced():
    hist = _gold_history()
    text = ("Centre $4,760.\n\n- The market's own forecast (GVZ implied volatility, 35.84%) implies a 12-month 10–90 range "
            "of **$2,847–$5,921**, wider on the downside than the model's range.")
    check = pq.check_market_ranges(text, hist)
    assert check["ok"] is False and "3029 to 5563" in check["detail"]
    fixed = pq.fix_market_ranges(text, hist)
    assert "$3,029–$5,563" in fixed and pq.check_market_ranges(fixed, hist) is None
    # The benchmark's own range, and the model's range beside it, pass.
    ok = ("The options market prices a 1-month range of $3,621 – $4,653. The model's first-month range ($3,800 – $4,400) "
          "is close to it.")
    assert pq.check_market_ranges(ok, hist) is None
    assert "answer_market_range_matches_benchmark" in goal.MECHANICAL_FIXES


# ---------------------------------------------------------------- D: the named clubs reach the planner; typed tables go


def _season_result(n=20):
    teams = [f"Club {chr(65 + k)}" for k in range(n)]
    rows = [{"team": t, "current": 28 - k, "expected_final": 83.5 - 2.5 * k, "expected_position": 1.0 + k,
             "final": {"p10": 75 - 2 * k, "median": 84 - 2 * k, "p90": 92 - 2 * k},
             "title": round(max(0.0, 0.75 - 0.1 * k), 3), "top_places": round(max(0.0, 1 - 0.07 * k), 3),
             "relegation": round(min(1.0, 0.02 * k), 3)} for k, t in enumerate(teams)]
    long = "x" * 150
    return teams, {"teams": rows, "settings": {"n_sims": 10000, "n_played": 110, "n_remaining": 270},
                   "files": [{"path": f"out/file{k}.csv", "sha256": "f" * 64, "bytes": 100} for k in range(8)],
                   "finishing": [{"team": t, "gap": 5.0, "goal_difference": 3.0, "xg_difference": -2.0, "matches": 11}
                                 for t in teams[:8]],
                   "notes": [long] * 5, "manifest": {"k": "v" * 60}, "figure_label": "simulated",
                   "backtest": {"origins": 6, "n_test": 416, "reading": long,
                                "models": {m: {"brier": 0.63, "rps": 0.217} for m in ("dixon_coles", "elo", "equal")},
                                "comparisons": [{"comparison": f"dixon_coles vs m{k} (rps)", "mean_difference": -0.01,
                                                 "verdict": "model_better"} for k in range(9)]}}


def test_d_every_named_club_is_in_the_view_before_any_note_is():
    """EPL: eight clubs were named and the view held one; the composer typed figures for the other seven."""
    teams, result = _season_result()
    view = sports_tool.observe_simulate(result, teams[:8])
    assert [r[0] for r in view["teams"]["rows"]] == teams[:8] and "named_teams_not_shown" not in view
    assert sports_tool._size(view) <= sports_tool.VIEW_BUDGET


def test_d_typed_team_tables_give_way_to_the_code_tables_at_the_finish():
    teams, result = _season_result()
    obs = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"teams": {"rows": []}}, "full": result}
    typed = ("Club A are favourites.\n\n### Observed standings\n| Team | Pts |\n|---|---|\n| Club A | 26 |\n| Club B | 25 |\n"
             "| Club C | 24 |\n\nMore text.")
    out = league_table.strip_team_tables(typed, [obs])
    assert "| Club A | 26 |" not in out and "More text." in out and "observed table" in out
    assert "answer_table_matches_data" in goal.MECHANICAL_FIXES


# ---------------------------------------------------------------- E: the data end is stated once


def test_e_the_series_view_states_its_newest_period_first():
    """VNUNEMP: the view listed eight quarters to 2026-Q3 and the answer gave 2026-Q3's value as 2025-Q3."""
    vals = [{"period": f"{2024 + (k + 3) // 4}-Q{(k + 3) % 4 + 1}", "value": 2.2 + 0.001 * k, "source": "u"} for k in range(8)]
    view = official_series_tool.observe({"values": vals, "label": "VN", "first": "2024-Q4", "last": "2026-Q3",
                                         "points": 8, "grain": "quarterly"})
    assert list(view)[0] == "data_end" and view["data_end"].startswith("2026-Q3: 2.207")


# ---------------------------------------------------------------- F: the cash rate's mean and the target in force


def test_f_the_target_in_force_is_kept_beside_the_month_mean():
    """AURATE: November's mean was 4.83 (three days at 4.60); the answer called it the target, which was 4.85."""
    def bdays(start, end, value_of):
        d, out = start, []
        while d <= end:
            if d.weekday() < 5:
                out.append((d, value_of(d)))
            d += dt.timedelta(days=1)
        return out
    rate = lambda d: 4.60 if d < dt.date(2026, 11, 4) else 4.85
    lines = ["F1 INTEREST RATES AND YIELDS - MONEY MARKET - DAILY", "Title,Cash Rate Target", "Series ID,FIRMMCRTD"]
    lines += [f"{d.strftime('%d-%b-%Y')},{v:.2f}" for d, v in bdays(dt.date(2026, 10, 1), dt.date(2026, 11, 26), rate)]
    _, added = store.rba_months_from_daily(b"date,FIRMMCRT\n2026-10-31,4.60\n", ("\n".join(lines) + "\n").encode(), TODAY)
    assert added[-1]["value"] < 4.85
    assert added[-1]["target_in_force"] == {"value": 4.85, "since": "2026-11-04", "as_of": "2026-11-26"}
    assert store.LANDING_VERSION >= 4


# ---------------------------------------------------------------- G: the MASE scale is a recent change


def test_g_the_backtest_scale_reads_recent_changes_not_the_whole_history():
    """SPX: from 1871 the scale was a fraction of an index point and a 24-month forecast scored MASE 44.5."""
    x = 5.0 * np.exp(0.004 * np.arange(1871))          # synthetic: exponential growth over 155 years
    recent = float(np.mean(np.abs(x[-120:] - x[-132:-12])))
    assert abs(rolling._mase_scale(x, 12) - recent) / recent < 0.01
    assert abs(price._scale(x, 12) - rolling._mase_scale(x, 12)) < 1e-9
    short = np.arange(30, dtype=float)
    assert rolling._mase_scale(short, 12) == 12.0


def test_total_supply_row_is_a_source_line_not_a_total_of_the_measure():
    # Round 20261203-144143 (GOLD): a WGC supply row was read as a total of the gold price and kept the answer partial.
    row = "| Supply | WGC Q3 2026: mine production 1,070.9 t (+3% YoY), total supply 1,368.6 t (-1% YoY) (S104) | Researched |"
    assert grounding.claimed_totals(row) == []
    assert grounding.claimed_totals("Total demand of 4,700 t was reported (S12).") == []
    assert grounding.claimed_totals("The total over the next 12 months is 52,000 dollars.") != []
    assert grounding.claimed_totals("Total demand over the horizon is 52,000 MWh.") != []


def test_scenario_probabilities_adding_up_is_not_a_total_of_the_measure():
    # Round 20261203-162533 (SPX): the sum of two scenario probabilities was read as a total of the index.
    line = "The two scenarios do not sum to 100% (total 86.7%); the remainder is the model's base case."
    assert grounding.claimed_totals(line) == []
    assert grounding.claimed_totals("The scenario probabilities add up to 90% in total.") == []
    assert grounding.claimed_totals("The total over the next 24 months is 118.2 points.") != []
    assert grounding.claimed_totals("Total sales over the horizon: 12,400 units.") != []


def test_a_total_beside_a_weight_unit_is_not_a_total_of_the_price():
    # Round 20261203-181808 (GOLD): ETF holdings in tonnes were read as a total of the gold price.
    line = "- **Investment flows**: Gold ETF holdings declined 45 tonnes in Oct-Nov 2026 to 3,180 tonnes total (Western outflows)."
    assert grounding.claimed_totals(line) == []
    assert grounding.claimed_totals("Total of 321 tonnes of official purchases in Q3.") == []
    assert grounding.claimed_totals("The total over the next 12 months is 52,000 dollars.") != []
    assert grounding.claimed_totals("Total sales over the horizon: 12,400 units.") != []


def test_european_number_format_in_a_source_grounds_the_english_figure_an_answer_rounds_from_it():
    # Round 20261204-000402 (EPL): fussballeuropa.com prints "Bilanz -1.487,1 Mio. EUR"; the answer's "EUR1,487m" matched nothing.
    src = [{"kind": "tool", "tool": "web_fetch", "args": {},
            "result": {"text": "Ausgaben 4.032,2 Mio. € Einnahmen 2.545,2 Mio. € Bilanz -1.487,1 Mio. € | Manchester City | 524,7 Mio. € |"}}]
    answer = "Net spend was -€1,487m on €4,032m out and €2,545m in; Manchester City spent €524.7m."
    assert grounding.unverified(answer, src, "goal") == []
    assert grounding.figures("Bilanz -1.487,1 Mio. €", references=False) == ["-1487.1m"]
    # a figure the page does not print is still unverified, and English separators are untouched
    assert "1,500m" in grounding.unverified("Net spend was €1,500m.", src, "goal")
    assert grounding.figures("revenue 1,487.1 and 12,345", references=False) == ["1,487.1", "12,345"]


def test_a_negative_recorded_value_matches_the_magnitude_a_table_cell_states():
    """Gold round 20261204-025143: "| Dollar rally | 20% | ... | \u2212$206/oz |" was listed as unverified against the scenario call's
    own last_shift of -206.437, because a cell is read as a magnitude and the record kept its sign."""
    history = [{"kind": "tool", "tool": "scenario_forecast", "args": {},
                "result": {"scenarios": [{"name": "Dollar rally on US exceptionalism", "probability": 0.2,
                                          "last_shift": -206.43735000000004}]}}]
    row = "| Scenario | Probability | Shift |\n|---|---|---|\n| Dollar rally on US exceptionalism | 20% | \u2212$206/oz |\n"
    assert grounding.entity_row_mismatches(row, history) == []
    wrong = row.replace("206", "260")
    assert grounding.entity_row_mismatches(wrong, history) == ["260"]


def test_the_verb_break_down_does_not_place_a_level_shift():
    """SPX round 20261204-025143: a scenario "US-China tariff truce breaks down Jan 2027" was read as a level shift in 2027."""
    verb = "- US–China tariff truce breaks down Jan 2027 (30%, judgement): −5% from month 2 for 12 months."
    assert grounding.claimed_shift_dates(verb) == []
    assert grounding.claimed_shift_dates("The scan found a break in 2027.") != []
    assert grounding.claimed_shift_dates("One structural break around 2024-02.") != []


def test_a_traded_band_edge_written_without_its_cents_is_the_printed_edge():
    """SPX round 20261204-025143: Kalshi prints "7,600 to 7,799.99"; the answer's "7,600-7,799" was listed as unverified."""
    history = [{"kind": "tool", "tool": "prediction_markets", "args": {},
                "result": {"text": "S&P close price end of 2026?\n| 7,600 to 7,799.99 | 19.5% |\n| 7,400 to 7,599.99 | 29.0% |"}}]
    assert grounding.unverified("The 7,600–7,799 band trades at 19.5%.", history, "forecast") == []
    assert grounding.unverified("The 7,600-7,799 band trades at 19.5%.", history, "forecast") == []
    assert grounding.unverified("The band to 7,801 trades at 19.5%.", history, "forecast") == ["7,801"]
    priced = [{"kind": "tool", "tool": "x", "args": {}, "result": {"text": "a coffee costs 5.99 here"}}]
    assert grounding.unverified("It costs 5.", priced, "forecast") == ["5"]


def test_a_citation_in_a_scenario_evidence_cell_is_not_a_figure():
    """AURATE round 20261204-040239: "[driver_map step 17]" in an Evidence cell was listed as unverified."""
    history = [{"kind": "tool", "tool": "scenario_forecast", "args": {},
                "result": {"scenarios": [{"name": "Inflation stickier than expected", "probability": 0.3, "shift": 0.3}]}}]
    row = ("| Scenario | Probability | Shift | Evidence |\n|---|---|---|---|\n"
           "| Inflation stickier than expected | 30% | +0.30 | Trimmed mean [driver_map step 17] |\n")
    assert grounding.entity_row_mismatches(row, history) == []
    assert grounding.entity_row_mismatches(row.replace("+0.30", "+0.45"), history) == ["0.45"]


def test_a_shift_year_before_a_comma_is_read_and_a_neighbouring_outlier_date_is_not_its_date():
    """SPX round 20261204-040239: the check named 1987 (an outlier's date) and never read the invented 1982."""
    text = "- Scan found six issues: a level shift in 1982, two outliers (1987-10, 2020-03), and a long memory tail."
    assert [y for y, _, _ in grounding.claimed_shift_dates(text)] == [1982]


def test_a_scenario_row_may_state_the_shift_pct_the_call_was_given():
    """Gold round 20261204-090648: "Fed hikes continue | 30% | ... | -8%" was judged against the result's last_shift of -330.3 and
    listed as unverified; shift_pct -8 was the scenario_forecast call's own input."""
    scenarios = [{"name": "Fed hikes continue", "probability": 0.3, "probability_source": "market", "shift_pct": -8,
                  "evidence": "LiveMint (2026-12-03)"},
                 {"name": "Geopolitical escalation", "probability": 0.25, "probability_source": "judgement", "shift_pct": 12,
                  "evidence": "GPR high regime"}]
    call = {"kind": "tool", "tool": "scenario_forecast", "args": {"pack": "p", "scenarios": scenarios},
            "result": {"scenarios": [{"name": "Fed hikes continue", "probability": 0.3, "last_shift": -330.3},
                                     {"name": "Geopolitical escalation", "probability": 0.25, "last_shift": 495.4}]}}
    row = "| Fed hikes continue | 30% | LiveMint (2026-12-03) | –8% |\n| Geopolitical escalation | 25% | GPR high regime | +12% |"
    table = "| Scenario | Probability | Source | Shift vs base |\n|---|---|---|---|\n" + row
    assert grounding.entity_row_mismatches(table, [call]) == []
    wrong = table.replace("–8%", "–9%")
    assert grounding.entity_row_mismatches(wrong, [call]) == ["9%"]
