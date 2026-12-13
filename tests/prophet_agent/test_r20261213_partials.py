"""Partials of the first evaluator.v16 rounds (2026-12-13)."""
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from prophet_agent.runtime import contracts, grounding

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "prophet_agent" / "sandbox"))
import prophet_lib as pl  # noqa: E402


# ---- Round 20261213-035815 (AURATE): save_series(df, value='FIRMMCRT', time='date') died on a keyword, then again with
# value_col/time_col, and the stall rule ended the mission.

FRAME = pd.DataFrame({"date": ["2026-01-31", "2026-02-28", "2026-03-31"], "FIRMMCRT": [4.35, 4.35, 4.10],
                      "note": ["a", "b", "c"]})


@pytest.mark.parametrize("value_kw,time_kw", [("value", "time"), ("value_col", "time_col"), ("column", "date_col")])
def test_save_series_takes_the_value_and_date_columns_of_a_frame_by_name(tmp_path, value_kw, time_kw):
    out = tmp_path / "s.json"
    pl.save_series(FRAME, path=str(out), **{value_kw: "FIRMMCRT", time_kw: "date"}, name="cash")
    data = json.loads(out.read_text())
    assert data["series"] == [4.35, 4.35, 4.10]
    assert data["dates"][0].startswith("2026-01-31")


def test_a_column_name_that_is_not_in_the_frame_is_refused_with_the_columns(tmp_path):
    with pytest.raises(ValueError, match="FIRMMCRT.*not a column|columns"):
        pl.save_series(FRAME.drop(columns="FIRMMCRT"), path=str(tmp_path / "s.json"), value="FIRMMCRT")


def test_a_column_name_without_a_frame_is_refused(tmp_path):
    with pytest.raises(ValueError, match="DataFrame"):
        pl.save_series([1.0, 2.0], path=str(tmp_path / "s.json"), value="x")


# ---- Round 20261213-035815 (SPX): "Based on NFCI reading –0.422 with positive Brier skill (step 6)" read the NFCI reading,
# written with an en dash, as a Brier score of 0.422.

def _brier_history():
    return [{"kind": "tool", "tool": "recession_probability", "result": {"brier_skill": 0.109, "scores": {"brier": 0.162}}}]


def test_an_index_reading_before_a_score_name_is_not_a_score():
    text = "Recession odds 11% (model; based on NFCI reading –0.422 with positive Brier skill, step 6)."
    assert contracts._scores_match(text, _brier_history()) == []


def test_a_score_that_no_call_stored_still_blocks():
    text = "The model's Brier score was 0.333 over the backtest."
    got = contracts._scores_match(text, _brier_history())
    assert got and got[0]["name"] == "answer_scores_match" and not got[0]["ok"]


# ---- Round 20261213-074406 (AURATE): "Hypotheses recorded (ledger, step 21): 9 entries covering level shifts, regime
# changes, scenario shifts" was read as nine level shifts against the scan's four.

def test_a_count_of_ledger_entries_about_shifts_is_not_a_shift_count():
    text = "Hypotheses recorded (ledger, step 21): 9 entries covering level shifts, regime changes and scenario shifts."
    assert grounding.claimed_shift_counts(text) == []


def test_a_shift_count_with_an_adjective_is_still_read():
    assert grounding.claimed_shift_counts("The scan found 4 major level shifts.")[0][0] == 4


def test_an_unknown_keyword_still_raises_with_the_column_hint(tmp_path):
    with pytest.raises(TypeError, match="value='<value column>'"):
        pl.save_series(FRAME, path=str(tmp_path / "s.json"), val="FIRMMCRT")


# ---- Round 20261213-045056 (SPX): the driver view row "$6,500-$7,000: 46.5% (thin market)" (a Kalshi bracket quoted with its
# price) failed answer_market_range_matches_benchmark against the 24-month implied range.

def _benchmark():
    from prophet_agent.runtime import prediction_quality as pq   # noqa: F401
    return [{"kind": "tool", "tool": "market_benchmark",
             "result": {"implied_range": [{"months": 24, "q10": 5276.0, "q90": 10350.0}]}}]


def test_a_bracket_quoted_with_its_price_is_not_a_market_range():
    from prophet_agent.runtime import prediction_quality as pq
    text = "| geopolitics | none | market bracket $6,500-$7,000: 46.5% (thin market) | end of 2026 |"
    assert pq.check_market_ranges(text, _benchmark()) is None


def test_a_range_given_as_the_markets_still_blocks():
    from prophet_agent.runtime import prediction_quality as pq
    got = pq.check_market_ranges("The options market implies a 24-month range of $6,500-$7,000.", _benchmark())
    assert got and not got["ok"]


# ---- Round 20261213-091703 (SPX): json.load(...)['values'] on a save_series file failed in four cells; no hint named the key.

def test_a_values_key_error_gets_the_series_shape_hint():
    from prophet_agent.tools.sandbox_tool import SERIES_SHAPE_HINT, _error_hint
    assert _error_hint({"stderr": "Traceback ...\n    series_data['values']\nKeyError: 'values'\n", "stdout": ""}) == SERIES_SHAPE_HINT
    assert "no 'values' key" in SERIES_SHAPE_HINT


# ---- Round 20261213-095052 (AURATE): "per 10% ToT rise; cash rate ≈1.5× gap" was read as a 10 % cash-rate figure.

def test_a_rate_base_past_a_clause_break_is_not_the_cash_rate():
    from prophet_agent.runtime.driver_quality import _topic_figures
    row = ("| | Commodities / terms of trade | RBA Commodity Price Index +2.9% Nov 2026 (rba.gov.au, 1 Dec 2026) | ToT rise | Up | "
           "Sized: 0.25–0.5 pp trimmed-mean inflation per 10% ToT rise; cash rate ≈1.5× inflation gap |")
    assert _topic_figures(row, "cash rate") == []


def test_a_cash_rate_figure_still_counts():
    from prophet_agent.runtime.driver_quality import _topic_figures
    assert _topic_figures("In November 2026 the board left a 4.60% cash rate in place.", "cash rate") == [4.6]
    assert _topic_figures("The cash rate target was raised to 4.95% in November 2026.", "cash rate") == [4.95]


# ---- Round 20261213-121020 (EPL): real played-match xG labelled "simulation data" in the driver map was read as invented data.

def test_simulation_figures_counted_over_played_matches_are_not_invented_data():
    from prophet_agent.runtime.contracts import check_answer_real_series
    row = ("| | **industrial** | xG over/underperformance | Arsenal +4.2 goals vs xG; Man City -1.8; Liverpool +0.3 (simulation xG "
           "table, 140 matches to 31 Oct 2026) | Finishing variance → points swing | up/down | Researched (simulation data) | Ongoing |")
    assert check_answer_real_series(row, "Forecast the 2026/27 Premier League final table") is None


def test_simulated_data_in_place_of_the_series_still_blocks():
    from prophet_agent.runtime.contracts import check_answer_real_series
    c = check_answer_real_series("The forecast uses simulated data for the missing results.", "Forecast the Premier League table")
    assert c is not None and not c["ok"]


# ---- Round 20261213-162851 (GOLD): "(1960–68)" left "68" as an unsupported figure.

def test_the_tail_of_a_dashed_year_range_is_not_a_figure():
    from prophet_agent.runtime import grounding
    assert "68" not in grounding.figures("Bretton Woods fixed-price era (1960\u201368) kept as observed.")
    assert "68" not in grounding.figures("the era 1960 \u2014 68 ended")


def test_a_backwards_range_a_month_and_evidence_are_left_alone():
    from prophet_agent.runtime import grounding
    assert "15" in grounding.figures("the share fell 2020\u201315 points")
    assert grounding.figures("the month 2026-11 was flat") == grounding.figures("the month 2026-11 was flat", False)
    assert "68" in grounding.figures("values 1960\u201368 in the file", references=False)


def test_a_dashed_season_is_still_dropped_whole_and_a_longer_span_keeps_its_first_year():
    from prophet_agent.runtime.grounding import figures
    assert figures("winter 2026–27") == []
    assert figures("the era (1960–68)") == ["1960"]


# ---- Round 20261213-172324 (GOLD): a negated item in the middle of a list was read as a denial of the items after it.

def test_a_no_inside_a_list_of_entries_denies_only_its_own_item():
    from prophet_agent.runtime.grounding import denied_findings
    text = ("all nine entries were data defects or features (censoring plateau, level shifts, no seasonality, outliers, "
            "heteroskedasticity, non-stationarity, short history, missing values, interpolation).")
    assert [t for t, _s, _ in denied_findings(text) if t in ("outliers", "missing", "level_shift")] == []


def test_a_real_denial_list_still_denies_every_item():
    from prophet_agent.runtime.grounding import denied_findings
    topics = {t for t, _s, _ in denied_findings("The scan found no level shifts, outliers or missing values.")}
    assert {"level_shift", "outliers", "missing"} <= topics
    assert "outliers" in {t for t, _s, _ in denied_findings("Nothing unusual: no outliers, level shifts or gaps.")}


# ---- Round 20261213-181316 (AURATE): a JavaScript-shell page fetched six times left five of nine lanes with no findings.

def test_a_tiny_page_that_comes_back_unchanged_is_dead_at_the_second_fetch_and_the_refusal_names_the_way_out():
    import pytest
    from prophet_agent import tools
    calls = []

    def fetch(args, key):
        calls.append(args["url"])
        return {"ok": True, "sha256": "a" * 64, "chars": 365, "note": "rendered (JavaScript shell: little text)"}

    run = tools.refuse_walled_hosts(fetch)
    for _ in range(tools.EMPTY_PAGE_FETCHES):
        run({"url": "https://budget.gov.au/2026-27/content/bp1/download/bp1.pdf"}, "k")
    with pytest.raises(ValueError) as err:
        run({"url": "https://budget.gov.au/2026-27/content/bp1/download/bp1.pdf"}, "k")
    assert "365 characters" in str(err.value) and "web_research" in str(err.value) and "search_open_data" in str(err.value)
    assert len(calls) == tools.EMPTY_PAGE_FETCHES


def test_a_tiny_page_that_changes_and_a_page_with_no_length_keep_the_old_rule():
    import pytest
    from prophet_agent import tools
    n = {"i": 0}

    def changing(args, key):
        n["i"] += 1
        return {"ok": True, "sha256": str(n["i"]).rjust(64, "0"), "chars": 100}

    run = tools.refuse_walled_hosts(changing)
    for _ in range(6):
        run({"url": "https://example.org/live"}, "k")          # a short page that changes is fetched again
    calls = []

    def unsized(args, key):
        calls.append(1)
        return {"ok": True, "sha256": "b" * 64}

    run2 = tools.refuse_walled_hosts(unsized)
    for _ in range(tools.SAME_PAGE_FETCHES):
        run2({"url": "https://example.org/x"}, "k")
    with pytest.raises(ValueError, match="same page"):
        run2({"url": "https://example.org/x"}, "k")


# ---- Rounds 20261214-004445 and 20261214-042728 (SPX): `.get('values', [])[-1]` on a save_series file returned an empty list
# and raised IndexError, which carried no hint; the same cell was re-sent four times and the stall rule ended the mission.

def test_an_empty_get_values_index_error_gets_the_series_shape_hint():
    from prophet_agent.tools.sandbox_tool import SERIES_SHAPE_HINT, _error_hint
    err = ("Traceback (most recent call last):\n  File \"program.py\", line 24, in <module>\n"
           "    print(f'  Last value: {series_data.get(\"values\", [])[-1]}')\n"
           "                           ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^\nIndexError: list index out of range\n")
    assert _error_hint({"stderr": err, "stdout": ""}) == SERIES_SHAPE_HINT
    err2 = "    data.get('dates', [])[0]\nIndexError: list index out of range\n"
    assert _error_hint({"stderr": err2, "stdout": ""}) == SERIES_SHAPE_HINT


def test_an_unrelated_index_error_gets_no_series_hint():
    from prophet_agent.tools.sandbox_tool import _error_hint
    assert _error_hint({"stderr": "    rows[5]\nIndexError: list index out of range\n", "stdout": ""}) is None


# ---- Round 20261214-042728 (EPL): an answer that says the xG weight was set to 0 was blocked as claiming xG was used.

def _sim_without_xg():
    return [{"kind": "tool", "tool": "simulate_season",
             "result": {"ok": True, "settings": {"signals": {"xg": 0, "market": 512, "market_fixtures": 0}}}}]


def test_an_xg_weight_set_to_zero_is_not_a_claim_of_use():
    from prophet_agent.runtime import prediction_quality as pq
    text = "- xG weight: set to 0 because neither history file carries HxG/AxG."
    assert pq.check_league_claims(text, _sim_without_xg()) is None


def test_a_claim_that_the_ratings_used_xg_still_blocks():
    from prophet_agent.runtime import prediction_quality as pq
    got = pq.check_league_claims("The ratings use xG weighted with results.", _sim_without_xg())
    assert got and not got["ok"]


# ---- Round 20261214-095259 (AURATE): the policy_rate size searches used the goal's words, and five families had none.

def test_a_policy_rate_size_brief_names_the_place_and_covers_the_unsized_families():
    from prophet_agent.research import driver_families as dfam
    goal = "Find Australia's official interest rate (the Reserve Bank of Australia cash rate) and forecast it"
    brief = dfam.size_brief(goal, "policy_rate", ["geopolitics", "sentiment", "fiscal_policy"])
    assert brief is not None
    task = brief["task"]
    assert "Find Australia" not in task.split("geopolitics: search")[1].split("sentiment:")[0]
    assert "sentiment: search" in task and "fiscal_policy: search" in task and "Australia" in task
    assert "at most two pages" in task and "working paper" in task


def test_other_domains_keep_their_own_size_searches():
    from prophet_agent.research import driver_families as dfam
    assert dfam.size_queries("equity_index")["geopolitics"] == dfam.SIZE_QUERIES["geopolitics"]
    assert "sentiment" not in dfam.size_queries("equity_index")
