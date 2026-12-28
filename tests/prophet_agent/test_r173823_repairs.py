"""Repairs from the audit of panel round 20261128-173823: superseded runs, stale figures, combination claims.

Every history here is hand-built; no figure is an observed result."""
from prophet_agent.runtime import goal, grounding
from prophet_agent.runtime import prediction_quality as pq


def _fr(h, centre, values, gains=None):
    res = {"table": values, "horizon": h}
    if gains:
        res["combination"] = {"weights": {"timesfm": 0.5, "naive": 0.5}, "gains": gains}
    return {"kind": "tool", "tool": "forecast_report", "args": {"horizon": h, "centre": centre}, "result": res}


def test_a_rerun_supersedes_the_earlier_call_with_the_same_centre_only():
    hist = [_fr(25, "combination", [4.31, 4.4]), _fr(12, "drift", [7143.0]), _fr(25, "combination", [4.52, 4.6]),
            _fr(24, "combination", [4.1])]
    assert goal.superseded_by(hist, start=1) == {1: 3}           # another horizon is another forecast (round 201606)
    text = goal._evidence_lines(hist)
    assert "1. [SUPERSEDED by step 3" in text and "2. [SUPERSEDED" not in text
    assert "4.52" in text


def test_a_figure_only_in_a_superseded_run_is_unverified():
    hist = [_fr(25, "combination", [4.31]), _fr(25, "combination", [4.52])]
    assert grounding.unverified("The rate ends at 4.52%.", hist, "g") == []
    assert grounding.unverified("The rate ends at 4.31%.", hist, "g") == ["4.31%"]


def test_combination_claims_follow_the_sign_of_the_backtest():
    gains = {"vs_equal_wis_pct": -0.41, "vs_best_so_far_wis_pct": 9.1, "vs_best_single_wis_pct": -12.95,
             "best_single": "timesfm"}
    hist = [_fr(60, "combination", [4.6], gains)]
    bad = pq.check_combination_claims("The combination beats TimesFM by 9.1%. It also beats equal weights by 0.4%.", hist)
    assert bad["ok"] is False and "-12.95" in bad["detail"] and "-0.41" in bad["detail"]
    good = pq.check_combination_claims("It beats the best candidate so far by 9.1% but trails TimesFM by 12.95% and "
                                       "equal weights by 0.41%.", hist)
    assert good["ok"] is True
    assert pq.check_combination_claims("", hist) is None
    assert pq.check_combination_claims("x", [_fr(60, "timesfm", [1.0])]) is None


def _lane(status, **spec):
    from prophet_agent.runtime import lanes
    return {"kind": "subagent", "lane": True, "status": status, "task": spec["task"], "brief": lanes.brief_key(spec)}


def test_only_a_brief_that_cannot_help_is_left_out():
    """Mission FOURDAY (2026-12-22): a word-count rule refused, three times, a lead that sent failed lanes with a new method."""
    from prophet_agent.runtime import lanes
    task = "Find the productivity results of the Australian four-day week pilots and who ran them"
    first = {"name": "Pilots", "task": task, "constraints": "use web_research"}
    ran = [_lane("partial", **first)]
    changed = {**first, "constraints": "read the publisher's own report with web_fetch"}
    assert lanes._not_run_before([changed], ran) == ([changed], []), "a new method is the lead's call"
    keep, skipped = lanes._not_run_before([first], ran)
    assert keep == [] and "word for word" in skipped[0]
    assert lanes._not_run_before([changed], [_lane("met", **first)])[0] == [], "a task already met is not sent again"
    assert lanes._not_run_before([first], [_lane("failed", **first)])[0] == [first], "a crash with no report may be retried"
    thrice = [_lane("partial", **{**first, "constraints": f"method {k}"}) for k in range(lanes.MAX_BRIEF_RUNS)]
    assert "sent 3 times" in lanes._not_run_before([changed], thrice)[1][0]


def test_a_refused_sub_agent_must_try_the_step_the_evaluator_named():
    from prophet_agent.runtime import goal as g
    asked = []

    class Brain:
        def decide(self, messages, schema, kind):
            asked.append(schema["properties"]["action"]["enum"])
            return {"action": "call_tool", "tool": "web_fetch", "args": {}, "rationale": "r"}

    def plan(last):
        g._decide_plan(Brain(), "g", {}, [last], g.Memo(), "", "", finish_now=False, out_of_calls=False, nested=True)
        return asked[-1]
    refused = {"kind": "evaluation", "verdict": "not_met", "missing": "x"}
    named = plan({**refused, "untried_step": {"tool": "web_fetch", "what": "the pilot report"}})
    assert "finish" in named, "finish stays on offer; the named step is advice in the note"
    assert "finish" in plan(refused), "with nothing left to try it may hand back what it has"


def test_every_team_of_the_simulation_is_appended_in_order():
    from prophet_agent.runtime import league_table
    teams = [{"team": f"Club {k}", "current": 30 - k, "expected_final": 80.0 - 2.5 * k, "expected_position": k + 1.2,
              "final": {"p10": 70 - 2 * k, "median": 80 - 2 * k, "p90": 90 - 2 * k}, "title": max(0.0, 0.4 - 0.05 * k),
              "top_places": 0.9 - 0.04 * k, "relegation": 0.01 * k} for k in range(20)]
    teams.reverse()
    hist = [{"kind": "tool", "tool": "simulate_season", "result": {"teams": teams[:6]},
             "full": {"teams": teams, "settings": {"n_sims": 10000, "n_played": 110, "n_remaining": 270,
                                                   "signals": {"history_matches": 0, "market": 0, "xg": 0}}}}]
    md = league_table.table_markdown(hist)
    rows = [ln for ln in md.splitlines() if ln.startswith("| ") and "Pos" not in ln]
    assert len(rows) == 20 and rows[0].startswith("| 1 | Club 0 | 30 | 80.0 | 70 to 90 |") and "40.0%" in rows[0]
    assert "signals counted: history_matches 0, market 0, xg 0" in md
    assert league_table.table_markdown([{"kind": "tool", "tool": "simulate_season", "full": {"teams": teams[:2]}}]) == ""
    msgs = goal._compose_messages("g", hist, goal.Memo(), "", "draft")
    assert "appended after your answer by code" in msgs[1]["content"]


def test_a_table_cell_matches_a_backtest_keyed_by_model_name():
    """Round 20261128-201606 (AUUNEMP): TimesFM 0.879 and drift 0.814 came from backtest_series, keyed by model name."""
    from prophet_agent.runtime import table_cells
    hist = [{"kind": "tool", "tool": "backtest_series", "result": {"models": {"timesfm": {"mase": 0.8792},
                                                                           "drift": {"mase": 0.8141}}}},
            {"kind": "tool", "tool": "forecast_report", "result": {"combination": {"candidates": [
                {"name": "timesfm", "mase": 4.4171}, {"name": "drift", "mase": 5.3959}]}}}]
    answer = "| Model | MASE |\n|---|---|\n| TimesFM | 0.879 |\n| Drift | 0.814 |\n"
    assert table_cells.mismatches(answer, hist) == []
    assert table_cells.mismatches(answer.replace("0.814", "0.700"), hist)[0]["stated"] == "0.700"



def test_a_backtest_of_a_saved_series_starts_the_combination_when_no_forecast_exists():
    """Round 20261128-201606 (GOLD): a backtest, a refused driver scan, a stall, and no forecast at all."""
    tools = {"forecast_report": object()}
    g = "Find the gold price (US dollars per troy ounce) and forecast it month by month over the next year with a range"
    src = {"run_id": "b36c", "file": "out/series.json"}
    hist = [{"kind": "tool", "tool": "backtest_series", "args": {"source": src, "horizon": 12, "price": True},
             "result": {"best_baseline": "drift"}}]
    step = goal._combination_step(g, hist, tools)
    assert step["args"]["source"] == src and step["args"]["horizon"] == 12 and step["args"]["centre"] == "combination"
    failed = [{**hist[0], "error": "boom"}]
    failed[0].pop("result")
    assert goal._combination_step(g, failed, tools) is None


def test_a_series_built_from_a_carried_official_series_keeps_its_source(tmp_path, monkeypatch):
    """Round 20261128-201606 (VNUNEMP): backtest_series refused the derived series four times ("a source needs id")."""
    import json
    from prophet_agent.tools import series_io
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    monkeypatch.setattr(series_io, "_fetch_record_exists", lambda url: url.startswith("https://www.nso.gov.vn/"))
    rid = "a" * 32
    carried = tmp_path / rid / "in" / "carried"
    carried.mkdir(parents=True)
    good = {"origin": "retrieved", "source_name": "Vietnam statistics office",
            "sources": [{"id": "S1", "url": "https://www.nso.gov.vn/release-q3-2026/"}]}
    (carried / "series_official.json").write_text(json.dumps({"series": {"u": [2.2]}, "provenance": good}))
    made_up = {"origin": "retrieved", "source_name": "GSO", "sources": [{"id": "official_series", "url": "https://gso.gov.vn"}]}
    got = series_io.traced_provenance(made_up, "out/series.json", rid)
    assert got["sources"][0]["url"].startswith("https://www.nso.gov.vn/") and got["inherited_from"] == "series_official.json"
    (carried / "series_official.json").write_text(json.dumps({"series": {"u": [2.2]}, "provenance": made_up}))
    import pytest
    with pytest.raises(ValueError, match="needs id"):
        series_io.traced_provenance(made_up, "out/series.json", rid)


def test_a_quoted_source_headline_is_not_a_claimed_total():
    """Round 20261128-201606 (AURATE): a quoted ABS headline blocked a cash-rate answer as a stated total."""
    quoted = '- **ABS (abs.gov.au, 3 Nov 2026):** "Total dwelling approvals rise 5.1% in September" - housing is picking up.'
    assert grounding.claimed_totals(quoted) == []
    assert grounding.claimed_totals("The total over the horizon is 52.3 percentage points.")


def test_a_series_that_is_another_column_of_the_table_is_caught(tmp_path, monkeypatch):
    """Round 20261128-222642 (GOLD): column 67 of the Pink Sheet (nickel, $/mt) was saved and forecast as gold."""
    import json
    from prophet_agent.tools import series_io
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    load, save = "a" * 32, "b" * 32
    (tmp_path / load / "in").mkdir(parents=True)
    rows = ["month,Copper ($/mt),Lead ($/mt),Tin ($/mt),Nickel ($/mt),Zinc ($/mt),Gold ($/troy oz)"]
    for k in range(30):
        rows.append(f"2024M{k % 12 + 1:02d},{9000 + k},{2000 + k},{30000 + k},{15000 + 7 * k},{2700 + k},{2600 + 50 * k}")
    (tmp_path / load / "in" / "world_bank_pink_sheet.csv").write_text("\n".join(rows))
    (tmp_path / save / "out").mkdir(parents=True)
    (tmp_path / save / "carried_from.json").write_text(json.dumps({"carried/gold_monthly.json": load}))
    goal = "Find the gold price (US dollars per troy ounce) and forecast it month by month over the next year"

    def hist(values):
        (tmp_path / save / "out" / "series.json").write_text(json.dumps({"series": {"Gold ($/troy oz)": values}}))
        return [{"kind": "tool", "tool": "forecast_report", "args": {"source": {"run_id": save, "file": "out/series.json"}},
                 "result": {"table": []}}]
    bad = pq.check_series_column(hist([15000 + 7 * k for k in range(30)]), goal)
    assert bad["ok"] is False and "Nickel ($/mt)" in bad["detail"]
    good = pq.check_series_column(hist([2600 + 50 * k for k in range(30)]), goal)
    assert good["ok"] is True and "Gold" in good["detail"]
    assert pq.check_series_column(hist([1.0 * k for k in range(30)]), goal) is None


def test_lanes_are_withdrawn_after_repeated_refusals():
    """Round 20261128-222642 (EPL): 50 lane plans, most refused, over 413 minutes."""
    refused = {"kind": "lanes", "error": "every lane in this plan already ran in this mission"}
    ran = {"kind": "lanes", "lanes": [], "summary": "2 lanes"}
    assert not goal.lanes_exhausted([ran, refused, refused])
    assert goal.lanes_exhausted([ran, refused, refused, refused])
    assert not goal.lanes_exhausted([refused, refused, ran])
    assert goal.lanes_exhausted([refused, ran] * 6)                   # six refusals in all, never three in a row
    assert not goal.lanes_exhausted([refused, ran] * 5)


def test_month_start_dates_and_month_years_are_read_as_months():
    """Round 20261128-222642 (AUUNEMP): '1982-09-01' for a scan's '1982-09'; '26' read from 'October 2026'."""
    from prophet_agent.runtime import contracts
    hist = [{"kind": "tool", "tool": "sandbox_python", "result": {"stdout": "Index 55 (1982-09): shift 1.2"}}]
    assert grounding.untraced_dates("The scan flagged a level shift on 1982-09-01.", hist, "g") == []
    assert grounding.untraced_dates("The scan flagged a level shift on 1982-10-01.", hist, "g") == ["1982-10-01"]
    fr = [{"kind": "tool", "tool": "forecast_report",
           "result": {"forecast": {"last_observed": {"date": "2026-10-01", "value": 4.865}}}}]
    found = [c for c in contracts.check_answer("The last observation is October 2026; it was 4.9%.", fr)
             if c["name"] == "answer_latest_value" and not c["ok"]]
    assert found == []


def test_a_future_covariate_can_name_a_saved_series_file(monkeypatch):
    """Round 20261129-051952 (AUUNEMP): a covariate given as {run_id, file} was refused eight times as 'not numbers'."""
    from prophet_agent.forecast import control
    from prophet_agent.tools import series_io
    monkeypatch.setattr(series_io, "resolve_series", lambda args: [("rba_cash_rate", [4.35] * 8 + [4.1] * 4)])
    got = control._covariates({"rba_cash_rate": {"run_id": "c" * 32, "file": "out/rba.json"}}, {}, 12, "future")
    assert list(got["rba_cash_rate"][-4:]) == [4.1] * 4
    import pytest
    with pytest.raises(ValueError, match="saved series file"):
        control._covariates({"x": ["a", "b"]}, {}, 2, "future")


def test_the_official_quarterly_figure_is_not_read_as_the_derived_series_value():
    from prophet_agent.runtime import contracts
    fr = [{"kind": "tool", "tool": "forecast_report",
           "result": {"forecast": {"last_observed": {"date": "2026-09-01", "value": 2.21348}}}}]
    flagged = [c for c in contracts.check_answer("The latest official figure is **2.22% in 2026-Q3**.", fr)
               if c["name"] == "answer_latest_value" and not c["ok"]]
    assert flagged == []
    wrong = [c for c in contracts.check_answer("The latest value is 4.1%.", fr)
             if c["name"] == "answer_latest_value" and not c["ok"]]
    assert wrong


def test_a_source_id_that_is_not_s_n_keeps_its_recorded_address_under_a_research_id(monkeypatch):
    """Round 20261207-012139 (SPX): a lane saved the official series with the id "official_series" and the Shiller address the
    harness had fetched and recorded; six calls changed the id in the call, where it is not read, and the mission stalled."""
    import pytest
    from prophet_agent.tools import series_io
    monkeypatch.setattr(series_io, "_fetch_record_exists", lambda url: url.startswith("https://img1.wsimg.com/"))
    raw = {"origin": "retrieved", "source_name": "Shiller + FRED SP500",
           "sources": [{"id": "official_series", "url": "https://img1.wsimg.com/blobby/x/ie_data.xls"},
                       {"id": "S1", "url": "https://img1.wsimg.com/blobby/y/other.xls"}]}
    got = series_io.check_provenance(raw, "out/series_prepared.json")
    assert [s["id"] for s in got["sources"]] == ["S2", "S1"] or sorted(s["id"] for s in got["sources"]) == ["S1", "S2"]
    assert {s["url"] for s in got["sources"]} == {"https://img1.wsimg.com/blobby/x/ie_data.xls", "https://img1.wsimg.com/blobby/y/other.xls"}
    unread = {**raw, "sources": [{"id": "official_series", "url": "https://example.org/never-read.xls"}]}
    with pytest.raises(ValueError, match="series file's own provenance block"):
        series_io.check_provenance(unread, "out/series_prepared.json")
