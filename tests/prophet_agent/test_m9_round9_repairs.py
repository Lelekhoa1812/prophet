"""Round 9 repairs: each test names the panel mission and the audit finding it comes from."""
from __future__ import annotations

import json

import pytest

from prophet_agent.runtime import contracts, goal, grounding
from prophet_agent.tools.sports_tool import VIEW_BUDGET, observe_simulate


def _row(team: str, i: int) -> dict:
    return {"team": team, "current": float(20 - i), "expected_final": 46.377 - i, "expected_rank_in_group": 6.14 + i,
            "final": {"median": 46.0 - i, "p10": 41.0 - i, "p90": 52.0 - i}, "playoff": 0.733}


# NBA: the call named 15 teams; the view showed the first six by standing (three of them named) and the planner paged
# 25 times through the full result, then stated a Brier score no tool produced.
def test_simulation_view_shows_the_teams_the_call_named():
    teams = [f"Team {i}" for i in range(30)]
    rows = [_row(t, i) for i, t in enumerate(teams)]
    named = teams[10:24]
    paths = {t: [{"game": g, "measured": g <= 20, "median": g * 0.5, "p10": g * 0.4, "p90": g * 0.6} for g in range(1, 83)]
             for t in named}
    view = observe_simulate({"teams": rows, "points_paths": paths, "standings": rows, "ratings": rows})
    table = view["teams"]
    shown = [r[0] for r in table["rows"]] + view.get("named_teams_not_shown", [])
    assert shown == named
    assert len(json.dumps(view, separators=(",", ":"))) <= VIEW_BUDGET
    first = dict(zip(table["columns"], table["rows"][0]))
    assert (first["p10"], first["median"], first["p90"]) == (31, 36, 42)          # whole numbers without a decimal point
    assert first["expected_final"] == 36.4 and "expected_rank_in_group" not in table["columns"]


def test_simulation_view_defaults_to_the_top_rows_when_every_team_has_a_path():
    rows = [_row(f"T{i}", i) for i in range(8)]
    paths = {r["team"]: [] for r in rows}
    view = observe_simulate({"teams": rows, "points_paths": paths})
    assert [r[0] for r in view["teams"]["rows"]] == [f"T{i}" for i in range(6)]


SCAN = {"findings": [
    {"id": "changepoints.level_shift", "severity": "major",
     "evidence": {"count": 4, "breaks": [{"at": "1979-01-01 00:00:00"}, {"at": "1990-10-01 00:00:00"},
                                         {"at": "2010-10-01 00:00:00"}, {"at": "2021-10-01 00:00:00"}]}},
    {"id": "outliers.share", "severity": "minor", "evidence": {"share_by_method": {"hampel": 0.031}, "severity_uses": "hampel"}},
    {"id": "values.missing", "severity": "minor", "evidence": {"missing_values": 65, "stamps": 1799}},
]}


def _saved_scan(tmp_path, scan=SCAN) -> list[dict]:
    run = "a" * 32
    (tmp_path / run / "out").mkdir(parents=True, exist_ok=True)
    (tmp_path / run / "out" / "scan.json").write_text(json.dumps(scan))
    return [{"kind": "tool", "tool": "sandbox_python", "result": {"run_id": run, "outputs": [{"path": "out/scan.json"}]}}]


# CPI, AUUNEMP, CO2 and SPX: the answer denied what the saved scan had flagged.
@pytest.mark.parametrize("answer, topic", [
    ("- No level shifts, outliers, or regime changes were flagged by the scan.", "level shifts"),
    ("- **Level shifts / regime changes**: None detected;", "level shifts"),
    ("Scan findings: no outliers, no missing values.", "outliers"),
    ("No gaps flagged in the series.", "missing values or gaps"),
])
def test_an_answer_may_not_deny_a_scan_finding(tmp_path, answer, topic):
    # Owner decision, 2026-12-22: wording checks are advisory. The contradiction is still detected and named, as a note.
    checks = contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path)
    bad = [c for c in checks if not c["ok"]]
    assert bad and bad[0]["severity"] == "note" and f"no {topic}" in bad[0]["detail"]
    assert contracts.blocking(bad) == []


@pytest.mark.parametrize("answer", [
    "No gaps were filled; the 65 missing closes were left as holidays.",
    "Checks not run: no structural-break test beyond the scan's level shifts.",
    "No structural break is modelled.",
    "There were no major outliers.",                       # the outlier finding is minor
    "Four level shifts (1979-01, 1990-10, 2010-10 and 2021-10) were kept as observed.",
    "No outliers needing treatment.",
])
def test_statements_that_do_not_deny_a_finding_pass(tmp_path, answer):
    checks = contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path)
    assert all(c["ok"] for c in checks), checks


# NGSTORAGE "one level shift in early 2012" against breaks from 2013-12; SPX "level shift (2020-03-23)" against breaks from 2021.
@pytest.mark.parametrize("answer, year", [("One level shift in early 2000 was kept.", 2000),
                                          ("one level shift (2020-03-23, COVID crash)", 2020)])
def test_a_shift_date_must_match_a_scan_break(tmp_path, answer, year):
    bad = [c for c in contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path) if not c["ok"]]
    assert bad and bad[0]["name"] == "answer_shift_dates_match" and str(year) in bad[0]["detail"]


def test_a_shift_date_near_a_break_passes(tmp_path):
    for answer in ("A level shift in late 1978 lifted the level.", "the break at 2010-09-20 is kept",
                   "level shifts since 1950 were all kept"):
        assert all(c["ok"] for c in contracts._scan_contradictions(answer, _saved_scan(tmp_path), tmp_path)), answer


# GISTEMP "7 level shifts" against 4. Owner decision, 2026-12-22: a count is wording, so it is a note; the mismatch is still named.
def test_a_wrong_shift_count_is_noted_for_one_series(tmp_path):
    checks = contracts.check_answer("The scan found 7 level shifts.", _saved_scan(tmp_path), run_root=tmp_path)
    bad = [c for c in checks if c["name"] == "answer_shift_count_matches"]
    assert bad and not bad[0]["ok"] and bad[0]["severity"] == "note" and "4" in bad[0]["detail"]
    assert "answer_shift_count_matches" not in {c["name"] for c in contracts.blocking(checks)}


# EPL: expected clubs from memory (last season's) made the claim, the planner and the evaluator reject this season's files.
def test_expected_members_from_memory_are_left_out():
    args = {"series_name": "epl", "expected_entities": ["Arsenal", "Burnley", "Leicester City"], "table_kind": "league"}
    out, unsourced = goal._drop_unsourced_entities(args, [], "Forecast the Premier League; Arsenal is one club")
    assert "expected_entities" not in out and out["expected_rows"] == 3 and unsourced == ["Burnley", "Leicester City"]
    hist = [{"kind": "tool", "tool": "download_web_data",
             "result": {"first_rows": [["1", "Arsenal", "Coventry"], ["2", "Hull", "Man Utd"]]}}]
    kept, none = goal._drop_unsourced_entities({"expected_entities": ["Arsenal", "Hull", "Coventry"]}, hist, "")
    assert kept["expected_entities"] == ["Arsenal", "Hull", "Coventry"] and none == []


def test_denials_and_dates_are_read_from_prose():
    assert ("outliers", "No level shifts, outliers or missing values were flagged.", False) in \
        grounding.denied_findings("No level shifts, outliers or missing values were flagged.")
    assert grounding.claimed_shift_dates("No level shift in 2012.") == []


# NEM: the 5-minute month file ended at 00:00 on 27 November, so the last daily mean was one reading and the forecast repeated it.
def test_a_partial_last_period_is_left_out(capsys):
    import numpy as np
    import pandas as pd

    from prophet_agent.sandbox import prophet_lib as pl
    t = pd.date_range("2026-11-01 00:05", "2026-11-27 00:00", freq="5min")
    df = pd.DataFrame({"t": t.astype(str), "v": np.arange(len(t)).astype(float)})
    s = pl.build_series(df, "v", "t", freq="D", agg="mean")
    assert str(s.index[-1].date()) == "2026-11-26" and len(s) == 26       # 1 November holds 287 of 288 rows: kept
    assert "partial edge periods: 2026-11-27" in capsys.readouterr().out
    closes = pl.build_series(df, "v", "t", freq="D", agg="last")
    assert str(closes.index[-1].date()) == "2026-11-27"                    # the last close of a day is still that close
    daily = pd.DataFrame({"t": pd.date_range("2026-11-01", "2026-11-26").astype(str), "v": 1.0})
    assert len(pl.build_series(daily, "v", "t", freq="D", agg="mean")) == 26


def _fc(date: str, value: float) -> list[dict]:
    return [{"kind": "tool", "tool": "timesfm_forecast", "result": {"point": [1.0], "last_observed": {"date": date,
                                                                                                    "value": value}}}]


# AUUNEMP: "Latest observed value: 4.1% (October 2026)" where October was 4.86 and 4.1 was January's.
def test_the_latest_value_is_the_last_observed_value():
    bad = contracts._latest_and_end("- Latest observed value: **4.1%** (October 2026).", _fc("2026-10-01", 4.864833))
    assert bad and bad[0]["name"] == "answer_latest_value" and bad[0]["severity"] == "block"
    for ok in ("- Latest observed value: **4.86%** (October 2026).", "The latest value is 4.9%.",
               "| Naive (last value) | 0.442 | baseline |", "The ABS release reported a latest value of 5.1%."):
        assert contracts._latest_and_end(ok, _fc("2026-10-01", 4.864833)) == [], ok


# SPX: "1,799 trading days, 2020-01-02 to 2026-11-27" with the last close on 2026-11-24.
def test_the_data_span_may_not_end_after_the_last_observation():
    said = "- Source: FRED series SP500 (1,799 trading days, 2020-01-02 to 2026-11-27)."
    bad = contracts._latest_and_end(said, _fc("2026-11-24", 7201.09))
    assert bad and bad[0]["name"] == "answer_data_end" and "2026-11-24" in bad[0]["detail"]
    for ok in ("- Source: FRED SP500, 2020-01-02 to 2026-11-24.", "The forecast window runs 2026-11-25 to 2026-12-22."):
        assert contracts._latest_and_end(ok, _fc("2026-11-24", 7201.09)) == [], ok


def test_a_forecast_records_where_the_observations_stop():
    from prophet_agent.tools.timesfm_tool import _last_observed
    assert _last_observed([1.0, 2.0, float("nan")], ["2026-11-01", "2026-11-02", "2026-11-03"]) == \
        {"value": 2.0, "date": "2026-11-02"}
    assert _last_observed([1.0, 3.5], None) == {"value": 3.5}


# Round 10 (SPX, CO2): an answer that listed the five shifts and then wrote "no regime change that would break the seasonal
# pattern" was blocked; a phrase about regimes does not deny findings the answer reports. AUUNEMP's denial still blocks.
def test_a_reported_finding_is_not_denied_by_a_later_phrase(tmp_path):
    said = ("The scan flagged 4 level shifts (1979-01-01, 1990-10-01, 2010-10-01, 2021-10-01); all were kept with no regime "
            "change detected that would break the seasonal pattern.")
    assert all(c["ok"] for c in contracts._scan_contradictions(said, _saved_scan(tmp_path), tmp_path))
    denied = "Scan flagged an outlier share of 3.1%; no missing months, no level shifts detected."
    bad = [c for c in contracts._scan_contradictions(denied, _saved_scan(tmp_path), tmp_path) if not c["ok"]]
    assert bad and "no level shifts" in bad[0]["detail"]
    assert not grounding.acknowledges("- **Level shifts / regime changes**: None detected;", "level_shift")


# Round 10 (EPL): six questions were refused for a question mark mid-text or "Top 4" against "Top 6", and four more for
# lacking "high-risk:" although the request said "Ask me which clubs to keep".
def test_club_questions_reach_the_person():
    from prophet_agent.runtime.questions import repair_questions, validate_for_goal
    q = {"header": "Clubs", "multiSelect": True, "question": "Which clubs should I keep? The table has 20 teams.",
         "options": [{"label": "Top 4 by current points", "description": "a"},
                     {"label": "Top 6 by current points", "description": "b"}]}
    fixed, notes = repair_questions([q])
    assert fixed[0]["question"] == "The table has 20 teams. Which clubs should I keep?" and notes
    assert validate_for_goal({"questions": fixed}, "") == []
    assert goal.ASKED_TO_ASK.search("Ask me which clubs to keep if the table has many rows.")


# Round 10 (EPL): a 22-row standings table typed from memory into validate_table.
def test_a_typed_table_must_trace_to_fetched_data():
    hist = [{"kind": "tool", "tool": "download_web_data",
             "result": {"first_rows": [["1", "Arsenal", "Coventry", "3 - 0"], ["2", "Hull", "Man Utd", "2 - 0"]]}}]
    typed = "Team,Pts\nArsenal,3\nLeicester,9\n"
    why = goal._typed_table_refusal("validate_table", {"csv": typed}, hist, "")
    assert why and "Leicester" in why
    assert goal._typed_table_refusal("validate_table", {"csv": "Team,Pts\nArsenal,3\nHull,3\n"}, hist, "") is None
    assert goal._typed_table_refusal("validate_table", {"dataset_id": "x"}, hist, "") is None


# Round 10 (NGSTORAGE): pd.read_csv on a file with title lines failed four times and the run stalled.
def test_a_preamble_parse_error_points_to_pl_load():
    from prophet_agent.tools.sandbox_tool import observe
    out = observe({"ok": False, "run_id": "r", "stdout": "", "outputs": [], "timed_out": False,
                   "stderr": "pandas.errors.ParserError: Error tokenizing data. C error: Expected 1 fields in line 5, saw 14\n"})
    assert "pl.load(path)" in out["hint"]


# Round 10 (NVDA): "closed at $148.82 on 2026-11-25", where the close that day was 149.30 (148.82 was a four-day mean).
def test_a_value_stated_for_the_last_day_is_that_days_value():
    bad = contracts._latest_and_end("Nvidia (NVDA) closed at $148.82 on 2026-11-25.", _fc("2026-11-25", 149.30))
    assert bad and bad[0]["name"] == "answer_latest_value"
    assert contracts._latest_and_end("Nvidia (NVDA) closed at $149.30 on 2026-11-25.", _fc("2026-11-25", 149.30)) == []
    assert contracts._latest_and_end("The mean of the last 4 closes on 2026-11-25 was $148.82.", _fc("2026-11-25", 149.3)) == []


# Round 10 (CPI): outside figures cited to philadelphiafed.org and fred.stlouisfed.org that neither fetched text holds.
def test_a_cited_source_must_hold_the_figure():
    hist = [{"kind": "tool", "tool": "web_research", "result": {"sources": [
        {"id": "S1", "final_url": "https://www.bls.gov/schedule/cpi.htm", "passages": [{"text": "Mar. 10, 2027 08:30 AM"}]},
        {"id": "S2", "final_url": "https://fred.stlouisfed.org/series/EXPINF27YR", "passages": [{"text": "Notes only."}]}]}},
        {"kind": "tool", "tool": "sandbox_python", "result": {"stdout": "2.3 2.5 2.7"}}]
    said = ("- **Cleveland Fed expected inflation (fred.stlouisfed.org, 10 Nov 2026):** long-run expectation at 2.3%.\n"
            "- **BLS schedule (bls.gov, undated):** the February CPI is released on 10 Mar 2027 at 08:30.\n"
            "- All sources (bls.gov and fred.stlouisfed.org) were read; 7 passages were kept.")
    assert grounding.source_bound_mismatches(said, hist) == ["2.3%"]


# Round 10 (CPI): an outside figure cited to one site but printed only by another is left out.
def test_an_outside_line_is_checked_against_the_site_it_cites(tmp_path):
    from prophet_agent.runtime.goal import _check_outside
    from prophet_agent.runtime.store import Store

    class C:
        pass
    store = Store(tmp_path / "s.sqlite")
    mid = store.create_mission("goal", {})
    c = C(); c.store, c.mission_id = store, mid
    store.tool_start(mid, 0, "web_research", {"queries": ["x"]}, "k0")
    store.tool_set("k0", "done", {"sources": [
        {"final_url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=CPIAUCSL", "passages": [{"text": "2026-01-01,2.5\n2.7"}]},
        {"final_url": "https://www.philadelphiafed.org/surveys", "passages": [{"text": "The survey is published quarterly."}]},
        {"final_url": "https://www.bls.gov/schedule/cpi.htm", "passages": [{"text": "Mar. 10, 2027 08:30 AM"}]}]})
    answer = ("Flat.\n\n## Outside context\n- **SPF (philadelphiafed.org, latest Q4 2026):** \"The survey is published "
              "quarterly\"; a pace near 2.5–2.7%.\n"
              "- **BLS (bls.gov, undated):** \"Mar. 10, 2027 08:30 AM\" for the February CPI.\n\n## Files\n- out/forecast.png")
    out, removed = _check_outside(c, answer)
    assert "2.5" in removed and "philadelphiafed" not in out and "bls.gov" in out and "1 outside claim(s)" in out


# Round 10 (GISTEMP): "ENSO-neutral conditions expected" where the cited CPC passage says a strong El Nino is likely.
def test_an_outside_line_needs_a_quote_from_its_site(tmp_path):
    from prophet_agent.runtime.goal import _check_outside
    from prophet_agent.runtime.store import Store

    class C:
        pass
    store = Store(tmp_path / "s.sqlite")
    mid = store.create_mission("goal", {})
    c = C(); c.store, c.mission_id = store, mid
    store.tool_start(mid, 0, "web_fetch", {"url": "x"}, "k0")
    store.tool_set("k0", "done", {"final_url": "https://www.cpc.ncep.noaa.gov/enso.html",
                                  "text": "El Niño continues to strengthen, with a strong-to-very strong El Niño likely."})
    answer = ("Flat.\n\n## Outside context\n"
              "- **CPC (cpc.ncep.noaa.gov, 12 Nov 2026):** ENSO-neutral conditions expected through early 2027.\n"
              "- **CPC (cpc.ncep.noaa.gov, 12 Nov 2026):** \"ENSO-neutral conditions expected\".\n"
              "- **CPC (cpc.ncep.noaa.gov, 12 Nov 2026):** \"a strong-to-very strong El Nino likely\", so warm months.\n"
              "\n## Files\n- out/forecast.png")
    out, removed = _check_outside(c, answer)
    assert out.count("cpc.ncep.noaa.gov") == 1 and "strong-to-very strong" in out and "2 outside claim(s)" in out


# Round 11: the latest-value check read a day (NGSTORAGE) and a count (NVDA) as the value, in sentences that gave it right.
def test_a_sentence_that_gives_the_last_value_passes():
    said = ("**Source:** EIA weekly storage (downloaded 27 Nov 2026, latest observation 20 Nov 2026 = 3,858 Bcf).")
    assert contracts._latest_and_end(said, _fc("2026-11-20", 3858.0)) == []
    said = ("**Source:** NVDA_daily.csv (Nasdaq historical, 2024-11-27 to 2026-11-27) -> out/series.json (close price, 521 "
            "points, last observed **$149.3 on 2026-11-25**).")
    assert contracts._latest_and_end(said, _fc("2026-11-25", 149.3)) == []
    assert contracts._latest_and_end("Latest observed value: 4.1% (October 2026).", _fc("2026-10-01", 4.864833))


# Round 11 (EPL): "Ask me which clubs to keep" was never asked.
def test_a_question_the_request_asks_for_is_a_checklist_item():
    items = contracts.progress([], asks=True)
    assert any("ask the person" in it["item"] and it["status"] == "todo" for it in items)
    done = contracts.progress([{"kind": "ask_user", "questions": [{}], "answers": {"q": "a"}}], asks=True)
    assert any("ask the person" in it["item"] and it["status"] == "done" for it in done)
    assert not any("ask the person" in it["item"] for it in contracts.progress([]))


def _sandbox(code: str, stdout: str) -> dict:
    return {"kind": "tool", "tool": "sandbox_python", "args": {"code": code}, "result": {"stdout": stdout}}


# Round 11 (AUUNEMP): "strength 0.34" and "1.7% outliers" were typed into a ledger line; the sandbox printed the ledger, so
# the numbers came back as tool output while the scan had measured 0.0 and 4.4 %.
def test_a_number_the_model_typed_into_its_code_is_not_evidence():
    seen = {"kind": "tool", "tool": "scan_series", "result": {"missing": 3141}}
    code = 'L.add("seasonal strength 0.34, outliers 1.7%, 3141 days filled")\nprint(L.render())'
    hist = [seen, _sandbox(code, "seasonal strength 0.34, outliers 1.7%, 3141 days filled")]
    typed = grounding._typed_numbers(hist)
    assert {"0.34", "1.7"} <= typed and "3141" not in typed            # 3141 was seen before the code typed it
    observed = " ".join(grounding._observed(hist))
    assert "0.34" not in observed and "3141" in observed


def test_a_cycle_strength_or_outlier_share_no_tool_measured_blocks():
    scan = {"kind": "tool", "tool": "scan_series",
            "result": {"seasonality": {"strength": 0.0}, "outliers": {"hampel": {"share": 0.044}}}}
    text = "A moderate annual cycle (strength 0.34). Outliers: 1.7% of points."
    names = [c["detail"] for c in contracts._named_measures(text, [scan], None)]
    assert len(names) == 2 and "0.34" in names[0] and "1.7%" in names[1]
    good = "No cycle (seasonal strength 0.00). Outliers: 4.4% of points."
    assert contracts._named_measures(good, [scan], None) == []


def test_a_strength_printed_by_a_helper_counts_as_measured():
    run = _sandbox("r = pl.seasonality(s)\nprint(r)", "cycle_strength 0.927 at lag 12")
    assert contracts._named_measures("A clear cycle with strength 0.93.", [run], None) == []


# Round 11 (GISTEMP): "period ~12 months" where the forecast measured 24 passed the cycle check.
def test_an_approximate_period_is_still_a_period():
    assert grounding.claimed_periods("A clear annual cycle (period ~12 months).")[0][0] == 12
    assert grounding.claimed_periods("seasonal period of about 7 days")[0][0] == 7


# Round 11 (NBA): the view held the named teams only and the answer said playoff odds "range from 72% (Lakers)" while an
# unnamed team had 73.5 %.
def test_the_simulation_view_names_the_extremes_over_every_team():
    rows = [_row(f"T{i}", i) for i in range(30)]
    rows[25]["playoff"] = 0.735
    rows[3]["playoff"] = 0.01
    paths = {f"T{i}": [] for i in range(10, 24)}
    view = observe_simulate({"teams": rows, "points_paths": paths})
    ext = view["all_teams_extremes"]
    assert ext["playoff"] == [["T25", 0.735], ["T3", 0.01]]
    assert ext["expected_final"] == [["T0", 46.4], ["T29", 17.4]]
    assert len(json.dumps(view, separators=(",", ":"))) <= VIEW_BUDGET
    assert "all_teams_extremes" not in observe_simulate({"teams": rows[:4], "points_paths": {}})


# Round 11 (GISTEMP, AUUNEMP): causes from memory written as a gloss, with no "due to", passed as warnings.
@pytest.mark.parametrize("text, flagged", [
    ("A level shift around 1979 (Pacific regime shift / satellite era) is kept.", True),
    ("One level shift after the COVID lockdown in April 2020.", True),
    ("One level shift (2020-03-23), magnitude +2.1 points.", False),
    ("No level shifts during the pandemic period were detected.", False),
    ("A regime break (e.g., oil spike, tariff shock) would invalidate the range.", False),
    ("The level shift after the 2020 lockdown matches the RBA statement in S2.", False),
])
def test_an_event_glossed_next_to_a_shift_is_a_cause(text, flagged):
    assert bool(grounding.uncited_causes(text)) is flagged


# Round 11 (CPI): a straight rising median was called flat (the shape test measures curvature), so the answer said the
# index would "stay near 337.5" while the median rose to 341.7.
def test_a_straight_median_that_moves_by_half_its_band_is_a_trend():
    import numpy as np
    from prophet_agent.forecast import health
    x = np.linspace(30, 337.476, 958) + np.random.default_rng(0).normal(0, 0.3, 958)
    p = [337.864, 338.676, 339.442, 340.348, 340.865, 341.720]
    q10 = [336.57, 336.37, 336.38, 336.27, 336.35, 336.59]
    q90 = [339.1, 340.6, 342.2, 343.9, 345.4, 347.2]
    out = health.assess(x, p, q10, q90)
    assert out["verdict"] == "ok" and "337.864 to 341.72" in out["median_path_note"]
    level = [337.5, 337.6, 337.5, 337.6, 337.5, 337.6]
    assert health.assess(np.r_[x[:-1], 337.5], level, q10, q90)["verdict"] == "flat_expected"


# Round 12 (NEM): two AEMO months (58 days) again, although the source title asks for six.
def test_a_month_file_download_names_the_months_to_fetch():
    from prophet_agent.tools.opendata_tools import _month_file_note
    note = _month_file_note("aemo_price_demand", {"month": "202602", "region": "NSW1"})
    assert "202509, 202510, 202511, 202512, 202601" in note
    assert _month_file_note("fred", {"series_id": "X"}) == ""


# Round 12 (NVDA): the pack's record had no top-level horizon, so a 20-step and a 44-step backtest both counted; each
# ranked a different rule best and the gate refused the 44-step pack on naive and on drift in turn.
def test_the_baseline_gate_judges_by_the_backtest_at_the_forecast_horizon():
    def bt(h, best, mase):
        return {"horizon": h, "best_baseline": best, "models": {k: {"mase": v} for k, v in mase.items()}}
    backtests = [bt(20, "naive", {"naive": 2.955, "drift": 3.194, "timesfm": 3.277}),
                 bt(44, "drift", {"naive": 4.136, "drift": 4.019, "timesfm": 4.464})]
    pack = {"config": {"horizon": 44}, "window": {"steps": 44}, "point": [1.0] * 44}
    assert contracts._baseline_gate({**pack, "centre": {"rule": "drift"}}, backtests)["ok"]
    assert not contracts._baseline_gate({**pack, "centre": {"rule": "naive"}}, backtests)["ok"]
    assert contracts._baseline_gate({"point": [1.0] * 20, "centre": {"rule": "naive"}}, backtests[:1])["ok"]


# Round 12 (NBA): ten teams named from memory; the leaders were not among them.
def test_the_simulation_view_lists_better_teams_the_call_did_not_name():
    rows = [_row(f"T{i}", i) for i in range(30)]
    paths = {f"T{i}": [] for i in range(5, 15)}
    view = observe_simulate({"teams": rows, "points_paths": paths})
    assert [r[0] for r in view["better_teams_not_named"]] == ["T0", "T1", "T2", "T3", "T4"]
    assert len(json.dumps(view, separators=(",", ":"))) <= VIEW_BUDGET


def _rec(period, step, **extra):
    return {"kind": "tool", "tool": "timesfm_forecast", "args": {},
            "result": {"point": [1.0, 2.0], "q10": [0.5, 1.5], "q90": [1.5, 2.5], "window": {"steps": 2},
                       "config": {"series_step": step, "horizon": 2}, "health": {"verdict": "ok", "period": period}, **extra}}


# Round 12 audit (GISTEMP): "Annual cycle measured at 24 months" on a monthly series; "Level shifts detected (e.g.,
# post-1970s acceleration)" where the scan's breaks were 1936, 1987, 2001 and 2014.
def test_a_cycle_called_annual_must_be_a_year_of_steps():
    obs = [_rec(24, 31.0)]
    assert contracts._annual_word("Annual cycle measured at 24 months (strength 0.55).", obs)
    assert contracts._annual_word("A strong annual cycle.", [_rec(12, 31.0)]) == []
    assert contracts._annual_word("A strong annual cycle.", [_rec(260, 1.0)]) == []       # business days
    assert contracts._annual_word("A strong annual cycle.", [_rec(10, 31.0)]) == []       # a short measured period
    assert grounding.claimed_periods("Annual cycle measured at 24 months.")[0][0] == 24


def test_a_shift_date_after_e_g_is_read():
    dates = grounding.claimed_shift_dates("Level shifts detected (e.g., post-1970s acceleration) are kept as observed.")
    assert dates and dates[0][0] == 1970


# Round 12 audit (CO2, CPI, GISTEMP): held-out coverage quoted without the tool's caveat that it is optimistic.
def test_optimistic_held_out_coverage_gets_its_caveat():
    cal = {"kind": "tool", "tool": "calibrate_intervals", "args": {},
           "result": {"heldout_coverage_raw": 0.69, "heldout_windows": 4, "selection": {"optimistic": True}}}
    text = "The calibrated band held 80% on held-out windows."
    out = contracts.add_calibration_caveat(text, [cal])
    assert out.endswith("chosen on the same 4 windows they are measured on.")
    assert contracts.add_calibration_caveat(out, [cal]) == out
    assert contracts.add_calibration_caveat("The forecast is 430 ppm.", [cal]) == "The forecast is 430 ppm."


# Round 12 audit (CPI, GISTEMP): shifts called real episodes while the scan asks whether they are recording errors.
@pytest.mark.parametrize("text", [
    "Scan flagged a level shift and several outliers; they were kept because they reflect real inflation episodes.",
    "Level shifts are real climate regime changes, not unit changes or errors.",
    "Four level shifts were found. They are genuine market moves.",
])
def test_calling_a_shift_real_is_a_cause(text):
    assert grounding.uncited_causes(text)


# Round 12 audit (EPL): "top four: 87%" where the simulation held 0.865 for the club.
def test_a_team_probability_must_be_the_simulated_value():
    sim = {"kind": "tool", "tool": "simulate_season", "args": {},
           "result": {"teams": [{"team": "Arsenal", "title": 0.343, "top_places": 0.8648, "relegation": 0.0},
                                {"team": "Chelsea", "title": 0.1, "top_places": 0.5, "relegation": 0.01}]}}
    text = "**Arsenal**\n- Probability to win the title: **34%**\n- Probability to finish in the top four: **87%**"
    assert contracts._team_probabilities(text, [sim])
    assert contracts._team_probabilities(text.replace("87%", "86%"), [sim]) == []
    assert contracts._team_probabilities("Arsenal title odds 34%, 95% CI from the backtest.", [sim]) == []


# Round 13: GISTEMP was blocked for the word "annual" inside a quoted BOM passage; AUUNEMP ended partial because two
# rewrites kept "kept as genuine regime changes".
def test_a_quoted_passage_is_not_an_annual_claim():
    quote = '- **BOM (bom.gov.au, 26 Nov 2026):** "timeseries are available for annual, seasonal and individual months".'
    assert contracts._annual_word(quote, [_rec(24, 31.0)]) == []


@pytest.mark.parametrize("text, kept", [
    ("- Three level shifts detected (1982-09, 1999-11, 2021-11); kept as genuine regime changes.", "2021-11); kept (cause"),
    ("- Scan flagged a level shift; they were kept because they reflect real inflation episodes.", "they were kept (cause"),
    ("A level shift around 1979 (Pacific regime shift / satellite era) is kept.", "around 1979 is kept."),
])
def test_an_uncited_cause_is_taken_out(text, kept):
    out = grounding.drop_uncited_causes(text)
    assert kept in out and grounding.uncited_causes(out) == []


# Round 13 (NEM): "Demand\n8,301 MW" on a fetched page; the escaped newline glued "n" to the figure, so it was refused.
def test_a_figure_after_a_newline_in_evidence_is_read():
    hist = [{"kind": "tool", "tool": "web_fetch", "args": {}, "result": {"text": "Spot Price\n$128.96\n/MWh\nDemand\n8,301 MW"}}]
    assert grounding.unverified("Live demand was 8,301 MW on 26 Nov 2026.", hist, "") == []


# Round 13 audit: NGSTORAGE "No level shifts or regime changes detected." counted as its own acknowledgement (the
# negation test missed the capital "No"); SPX "Two unexplained regime shifts" against five breaks; NVDA "winsorised the 2
# outliers" with no treatment applied and "(real regime moves)" given as a cause; NBA "74%" under a legend line.
def test_a_capitalised_denial_is_not_an_acknowledgement():
    assert not grounding.acknowledges("- No level shifts or regime changes detected.", "level_shift")
    assert grounding.acknowledges("The scan detected 5 level shifts.", "level_shift")


def test_a_shift_count_with_an_adjective_is_read():
    assert grounding.claimed_shift_counts("Two unexplained regime shifts detected (2021-01-07, 2023-12-07).")[0][0] == 2
    assert grounding.claimed_shift_counts("Two of the level shifts were kept.") == []


def test_a_treatment_the_answer_claims_must_be_applied():
    ledger = {"kind": "tool", "tool": "sandbox_python",
              "args": {"code": "L.add('outliers', 'will test winsorised copy in control_lab')"}, "result": {}}
    lab = {"kind": "tool", "tool": "control_lab", "args": {"candidates": ["replace_outliers"]}, "result": {}}
    text = "Ledger decisions: kept the level shifts, winsorised the 2 outliers."
    assert grounding.unapplied_treatments(text, [ledger, lab])
    applied = {"kind": "tool", "tool": "sandbox_python", "args": {"code": "s = pl.winsorize(s, 0.01)"}, "result": {}}
    assert grounding.unapplied_treatments(text, [ledger, applied]) == []
    assert grounding.unapplied_treatments("Winsorised outliers were tested in control_lab.", [lab]) == []


def test_real_moves_in_brackets_are_a_cause_and_only_the_bracket_goes():
    t = "- Ledger decisions: kept all 3 level shifts (real regime moves), winsorised the 2 outliers."
    assert grounding.uncited_causes(t)
    assert grounding.drop_uncited_causes(t) == "- Ledger decisions: kept all 3 level shifts (cause not established), winsorised the 2 outliers."


def test_a_probability_under_a_legend_line_is_checked():
    sim = {"kind": "tool", "tool": "simulate_season", "args": {},
           "result": {"teams": [{"team": "San Antonio Spurs", "playoff": 0.7347}, {"team": "Boston Celtics", "playoff": 0.46}]}}
    text = ("### Final win totals\nEach row: current wins -> expected wins, playoff probability.\n\n"
            "- San Antonio Spurs: 15 -> **46**, 74%\n- Boston Celtics: 12 -> 43, 46%")
    assert contracts._team_probabilities(text, [sim])
    assert contracts._team_probabilities(text.replace("74%", "73%"), [sim]) == []


# Round 13 audit (NVDA): a variance change and a trend bend reported as scan findings; the scan has no such check.
def test_a_scan_category_the_scan_does_not_have_is_invented():
    findings = [{"id": "changepoints.level_shift"}, {"id": "outliers.share"}]
    text = "- 7 scan findings: 3 level shifts, 2 outliers, 1 variance change, 1 trend bend."
    assert contracts._invented_categories(text, findings)[0] == "variance change"
    assert contracts._invented_categories("A regime change would widen the variance.", findings) is None


# Round 14: GISTEMP's corrected rewrite was blocked for "Seasonality was set to 12 months (annual cycle) as specified" (a
# setting, not a measurement); EPL's season simulation did not count as a stored forecast.
def test_a_setting_called_annual_is_not_a_measured_claim():
    assert contracts._annual_word("Seasonality was set to 12 months (annual cycle) as specified.", [_rec(24, 31.0)]) == []
    assert contracts._annual_word("A strong annual cycle.", [_rec(24, 31.0)])


def test_a_season_simulation_is_a_stored_forecast():
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"teams": [{"team": "Arsenal", "title": 0.34}]}}
    checks = contracts.check_answer("Arsenal are forecast to finish on 79 points (median).", [sim])
    assert all(c["ok"] for c in checks if c["name"] == "answer_forecast_stored")


# Round 14 (AUUNEMP): a downloaded file carried with the id of a run that wrote nothing was refused nine times; an empty
# frame was saved as a series of length 0.
def test_a_carried_download_is_mounted_whatever_run_it_names(tmp_path):
    from prophet_agent.tools.sandbox_tool import carried_inputs
    f = tmp_path / "abs_sdmx.csv"
    f.write_text("a,b\n1,2\n")
    out = carried_inputs([{"file": "abs_sdmx.csv", "run_id": "c" * 32}], {"abs_sdmx.csv": f})
    assert out == {"carried/abs_sdmx.csv": f}


def test_an_empty_series_is_not_saved(tmp_path):
    import pandas as pd
    from prophet_agent.sandbox import prophet_lib as pl
    with pytest.raises(ValueError, match="is empty"):
        pl.save_series(pd.Series([], dtype=float), str(tmp_path / "s.json"))


# Round 14 follow-ups: the NBA view named only 6 better teams (Miami, Phoenix left out); CPI's "cycle strength 0.99" came
# with no period.
def test_the_sports_view_lists_up_to_ten_better_teams():
    import inspect
    from prophet_agent.tools import sports_tool as st
    assert inspect.signature(st.skipped_leaders).parameters["limit"].default == 10
    assert st.VIEW_BUDGET == 3250


def test_cycle_strength_is_none_without_a_period():
    import numpy as np
    from prophet_agent.forecast import health
    y = np.linspace(100, 200, 120)          # a pure trend: no cycle
    out = health.assess(y, np.linspace(200, 210, 12))
    assert out["period"] is None
    assert out["cycle_strength"] is None


def test_a_date_before_level_shifts_is_not_a_count():
    """Round 20 (NVDA): 'the 2025-07-09 and 2026-04-14 level shifts' was read as 14 shifts and blocked a correct draft."""
    assert grounding.claimed_shift_counts("Already reflected in the 2025-07-09 and 2026-04-14 level shifts.") == []
    assert grounding.claimed_shift_counts("Since the 29/10/2026 level shift the range widened.") == []
    assert grounding.claimed_shift_counts("Three level shifts (2025-07-09, 2026-04-14).")[0][0] == 3
    assert grounding.claimed_shift_counts("The scan found 3 level shifts.")[0][0] == 3


def test_a_heading_ends_a_clubs_section_so_outside_context_is_not_read_against_it():
    """Round 20261202-211132 (EPL): under "## Outside context" a Bank of England line ("inflation about 5% by mid-2027") was read as
    Arsenal's probability, the last club named before the heading."""
    sim = {"kind": "tool", "tool": "simulate_season", "args": {},
           "result": {"teams": [{"team": "Arsenal", "title": 0.764, "top_places": 0.993, "relegation": 0.0},
                                {"team": "Chelsea", "title": 0.1, "top_places": 0.5, "relegation": 0.01}]}}
    text = ("- Arsenal title chance: **76.4%**\n## Outside context\n"
            "- football365.com: wage bills reinforce relegation risk for newly promoted sides.\n"
            "- bankofengland.co.uk (5 Nov 2026): inflation is expected to reach about 5% by mid-2027.")
    assert contracts._team_probabilities(text, [sim]) == []
    wrong = text.replace("76.4%", "70%")
    assert contracts._team_probabilities(wrong, [sim])


def test_a_probability_a_line_calls_a_judgement_is_not_the_simulated_value():
    """Round 20261203-040423 (EPL): "Liverpool's defensive stability supports current points pace (judgement, 60% probability)"."""
    sim = {"kind": "tool", "tool": "simulate_season", "args": {},
           "result": {"teams": [{"team": "Liverpool", "title": 0.069, "top_places": 0.775, "relegation": 0.0}]}}
    line = ('- **BBC Sport (1 Dec 2026):** "Van Dijk played every minute" - so Liverpool’s defensive stability supports '
            'current points pace (judgement, 60% probability).')
    assert contracts._team_probabilities(line, [sim]) == []
    assert contracts._team_probabilities("Liverpool top four probability 60%.", [sim])


def test_a_quoted_outside_page_figure_is_not_read_as_the_simulated_team_probability():
    # Round 20261203-230138 (EPL): an outside page's quoted "Arsenal 67% to win the league" was read against the simulation.
    sim = {"kind": "tool", "tool": "simulate_season", "args": {},
           "result": {"teams": [{"team": "Arsenal", "title": 0.742, "top_places": 0.994, "relegation": 0.0}]}}
    page = ("Title probability by club:\n- **statsultra.com (28 Dec 2025):** “Premier League 2026/27: Arsenal 67% to win the "
            "league” earlier simulation, lower.")
    assert contracts._team_probabilities(page, [sim]) == []
    assert contracts._team_probabilities('**Arsenal**\n- Title probability: 67% (quoted: "Arsenal 74% to win")', [sim])
    assert contracts._team_probabilities("**Arsenal**\n- Probability to win the title: **67%**", [sim])
    assert contracts._team_probabilities("**Arsenal**\n- Probability to win the title: **74%**", [sim]) == []


def test_a_plateau_share_before_a_comma_list_of_outlier_shares_is_not_an_outlier_claim():
    """Live (GOLD 278da80b, round 20261207-193654): the answer's censoring plateau share (1.2% of values) was read as an outlier
    share, because the match crossed the closing bracket and the comma. The outlier shares that follow are the measured ones."""
    from prophet_agent.runtime.contracts import _OUTLIER_CLAIM
    gold = ("a plateau at the upper bound (censoring.plateau, 1.2% of values), and outlier shares of 0.0%, 3.1%, 12.8%, "
            "21.2% across the four regimes")
    tokens = [m.group(1) or m.group(2) for m in _OUTLIER_CLAIM.finditer(gold)]
    assert tokens == ["0.0"], tokens
    # a share that really is an outlier claim is still read, on either side of the word
    assert [m.group(1) or m.group(2) for m in _OUTLIER_CLAIM.finditer("The series has outliers: 1.7% of points.")] == ["1.7"]
    assert [m.group(1) or m.group(2) for m in _OUTLIER_CLAIM.finditer("About 4.4% of points are outliers.")] == ["4.4"]
