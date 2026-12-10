"""Repairs from the audit of round 20261209-160027 (docs/prophet/AUDIT_20261209.md)."""
from prophet_agent.runtime import grounding


def _tool(tool, args, result=None, error=None):
    h = {"kind": "tool", "tool": tool, "args": args}
    if error is not None:
        h["error"] = error
    else:
        h["result"] = result
    return h


def test_a_figure_the_lead_typed_into_driver_map_is_not_evidence():
    rec = {"family": "concentration_themes", "magnitude": "Top 10 = 35.56% of index weight; within 1-2 quarters"}
    hist = [_tool("driver_map", {"action": "record", "findings": [rec]},
                  {"recorded": 1, "findings": [rec]})]
    assert grounding.unverified("The largest ten hold 35.56% of the index.", hist, "") == ["35.56%"]
    # the same figure printed by a computing tool grounds it
    hist.append(_tool("sandbox_python", {"code": "print(w[:10].sum())"}, {"stdout": "35.56"}))
    assert grounding.unverified("The largest ten hold 35.56% of the index.", hist, "") == []


def test_what_scenario_forecast_computes_stays_evidence():
    args = {"pack": "a" * 32, "scenarios": [{"name": "US recession", "probability": 0.117, "shift_pct": -15}]}
    res = {"base_end": {"q50": 8019.2}, "mixture_end": {"q10": 6037.4, "q50": 8047.1, "q90": 10761.9},
           "scenarios": [{"name": "US recession", "probability": 0.117}]}
    hist = [_tool("scenario_forecast", args, res)]
    assert grounding.unverified("The mixture ends at 8,047 (range 6,037 to 10,762).", hist, "") == []
    # a numeric setting the call applied (the scenario's probability) may be quoted as the forecast's configuration
    assert grounding.unverified("The recession scenario carries 11.7%.", hist, "") == []
    # but a figure inside the lead's evidence text is not grounded by its echo
    args["scenarios"][0]["evidence"] = "NFCI model reads 0.384 standard deviations"
    res["scenarios"][0]["evidence"] = "NFCI model reads 0.384 standard deviations"
    assert grounding.unverified("Conditions read 0.384 standard deviations.", hist, "") == ["0.384"]


def test_a_cap_refusal_grounds_the_fitted_probabilities_but_not_the_leads_text():
    args = {"pack": "a" * 32, "scenarios": [{"name": "AI capex bust of 0.09", "probability": 0.1,
                                             "probability_source": "judgement", "shift_pct": -12}]}
    err = ("the judgement scenarios move the forecast 0.317 nats from the base; the budget is 0.05. Send the same scenarios "
           "with these probabilities: AI capex bust of 0.09 0.022")
    hist = [_tool("scenario_forecast", args, error=err)]
    assert grounding.unverified("The AI scenario was cut to 0.022.", hist, "") == []
    assert grounding.unverified("The bust is 0.09 of output.", hist, "") == ["0.09"]


def test_the_month_in_progress_is_not_saved_as_an_observation(monkeypatch):
    from prophet_agent.opendata import sp500_long
    import importlib
    ost = importlib.import_module("prophet_agent.tools.official_series_tool")
    built = {"series": [{"date": "2026-10-01", "value": 7300.0, "source": "fred"},
                        {"date": "2026-11-01", "value": 7390.2, "source": "fred"},
                        {"date": "2026-12-01", "value": 7346.21, "source": "fred", "partial": "mean of 5 closes so far"}],
             "first": "2026-10-01", "last": "2026-12-01", "points": 3, "splice": {}, "sources": ["fred"], "failures": [],
             "measure": "index points", "source_label": "test"}
    monkeypatch.setattr(sp500_long, "build", lambda fetch: built)
    saved = {}
    out = ost._sp500("sp500_monthly_long", lambda u: b"", lambda name, dates, values, prov=None:
                     saved.update(dates=dates, values=values) or {"run_id": "r", "file": "f"})
    assert saved["dates"][-1] == "2026-11-01" and 7346.21 not in saved["values"]
    assert out["last"] == "2026-11-01" and out["points"] == 2
    assert out["partial_month"]["period"] == "2026-12" and "not a monthly observation" in out["partial_month"]["note"]
    assert "partial_month" in ost.observe(out)


def test_accuracy_paragraph_reads_the_delivered_band():
    from prophet_agent.runtime import contracts
    band = {"coverage_scored": 0.766, "widened": True,
            "calibration": {"windows": 94, "below_p10": 0.052, "above_p90": 0.182, "above_median": 0.7}}
    obs = [{"kind": "tool", "tool": "forecast_report", "args": {"centre": "combination"},
            "result": {"run_id": "a" * 32, "forecast": {"centre": {"band": band}}}}]
    got = contracts._delivered_band(obs)
    assert got == {"coverage": 0.766, "windows": 94, "below": 0.052, "above": 0.182, "above_median": 0.7, "widened": True}


def test_no_room_for_judgement_is_said_plainly_not_as_probability_zero():
    import pytest
    from prophet_agent.forecast import scenarios as sc
    out = [{"name": "Recession", "probability": 0.5, "probability_source": "model"},
           {"name": "Escalation", "probability": 0.05, "probability_source": "judgement"}]
    with pytest.raises(ValueError) as e:
        sc.within_caps(out)
    assert "no room for judgement" in str(e.value) and " 0;" not in str(e.value) and "drop 'Escalation'" in str(e.value)


def test_a_probability_in_the_reason_is_not_read_as_the_move():
    from prophet_agent.forecast import scenarios as sc
    s = {"why": "markets give a 90% chance of a hold"}
    sc._check_shift_scale("Hold", s, -0.9, False, None)          # no refusal
    import pytest
    with pytest.raises(ValueError):
        sc._check_shift_scale("Crash", {"why": "a fall of 90%"}, -0.9, False, None)


def test_a_clipped_observation_leads_with_its_error():
    from prophet_agent.runtime import goal
    obs = {"tool": "scenario_forecast", "args": {"scenarios": ["x" * 5000]}, "error": "Send the same scenarios with 0.022"}
    s = goal._clip(obs)
    assert s.startswith("[scenario_forecast] error: Send the same scenarios with 0.022")


def test_an_unmatched_market_label_is_refused_with_the_stored_prices_not_relabelled():
    from prophet_agent.runtime import prediction_quality as pq
    pm = {"kind": "tool", "tool": "prediction_markets", "args": {"query": "fed funds"},
          "result": {"events": [{"title": "Fed funds upper bound above 4.00% after March 2027",
                                 "markets": [{"outcome": "Yes", "yes": 0.97, "thin": True}]}]}}
    sc = {"kind": "tool", "tool": "scenario_forecast",
          "args": {"pack": "a" * 32, "scenarios": [{"name": "Fed holds above 4%", "probability": 0.25,
                                                     "probability_source": "market", "evidence": "fed funds pricing",
                                                     "shift_pct": -5}]},
          "result": {"run_id": "b" * 32}}
    hist = [pm, sc]
    assert pq.market_source_fix(hist) is None or \
        pq.market_source_fix(hist)["scenarios"][0]["probability_source"] == "market"
    chk = pq.check_market_probability(hist)
    assert chk and chk["ok"] is False
    assert "Market prices this mission read: Fed funds upper bound above 4.00% after March 2027: Yes 0.97 (thin)" in chk["detail"]


def _trend_cands():
    import numpy as np
    from prophet_agent.forecast import candidates as cd
    rng = np.random.default_rng(3)
    y = 100 * np.exp(np.cumsum(0.008 + 0.01 * rng.standard_normal(400)))      # a price rising 0.8% a period
    cands, _, rel = cd.build(y, [], domain="equity_index", place=None, engine=None, fetch=None)
    return y, cands, rel


def test_a_centre_that_runs_low_on_a_trend_is_moved_when_the_move_earns_it():
    from prophet_agent.forecast import ensemble as en
    y, cands, rel = _trend_cands()
    res = en.run(y, 12, cands, n_origins=120, step=1, min_train=60, relative=rel)
    loc = res["location"]
    assert loc["adopted"] is True and loc["wis_after"] < loc["wis_before"]
    assert loc["above_median_after"] < loc["above_median_before"]
    assert all(v > 0 for v in loc["shift_by_third"])          # the centre moves up on a rising price


def test_no_move_on_a_series_without_a_bias():
    import numpy as np
    from prophet_agent.forecast import candidates as cd, ensemble as en
    rng = np.random.default_rng(5)
    y = 4 + np.cumsum(0.05 * rng.standard_normal(300))        # a level with no drift
    cands, _, rel = cd.build(y, [], domain="policy_rate", place=None, engine=None, fetch=None)
    res = en.run(y, 12, cands, n_origins=100, step=1, min_train=60, relative=rel)
    assert res["location"]["adopted"] is False


def test_too_few_windows_leave_the_centre_alone():
    import numpy as np
    from prophet_agent.forecast import ensemble as en
    rows = [(i, np.zeros((3, 9))) for i in range(5)]
    report, out, shift = en.learn_location(rows, list(range(5)), 3, np.ones((5, 3)), np.ones(5), 1.0)
    assert report["adopted"] is False and shift is None and out is rows


def test_a_host_that_times_out_twice_is_not_fetched_again_in_the_mission():
    import pytest
    from prophet_agent.tools import refuse_walled_hosts
    calls = []

    def fetch(args, key):
        calls.append(args["url"])
        return {"ok": False, "note": "fetch failed: ConnectTimeout"}
    guarded = refuse_walled_hosts(fetch)
    guarded({"url": "https://www.worldgoldcouncil.org/a"}, "k1")
    guarded({"url": "https://www.worldgoldcouncil.org/b"}, "k2")
    with pytest.raises(ValueError, match="did not answer 2 times"):
        guarded({"url": "https://www.worldgoldcouncil.org/c"}, "k3")
    assert len(calls) == 2


def test_a_consent_wall_blocks_the_host_and_a_server_error_the_address(monkeypatch):
    import pytest
    from prophet_agent.research import archive
    from prophet_agent.tools import refuse_walled_hosts
    monkeypatch.setattr(archive, "snapshot", lambda url: None)
    notes = {"https://www.asx.com.au/x": "interstitial consent_wall (consent wall), not read: cookie",
             "https://www.cbo.gov/y": "HTTP 503"}
    guarded = refuse_walled_hosts(lambda args, key: {"ok": False, "note": notes[args["url"]]})
    guarded({"url": "https://www.asx.com.au/x"}, "k1")
    with pytest.raises(ValueError, match="consent wall"):
        guarded({"url": "https://www.asx.com.au/other"}, "k2")
    guarded({"url": "https://www.cbo.gov/y"}, "k3")
    with pytest.raises(ValueError, match="already answered HTTP 503"):
        guarded({"url": "https://www.cbo.gov/y"}, "k4")


def test_a_failed_fetch_is_remembered_across_missions(tmp_path, monkeypatch):
    from prophet_agent.research import fetch as rf
    live = []

    def fake(url, **kw):
        live.append(url)
        return rf._failed(url, "HTTP 404", status=404)
    monkeypatch.setattr(rf, "_fetch", fake)
    first = rf.fetch_page("https://www.rba.gov.au/guessed", cache_dir=tmp_path)
    second = rf.fetch_page("https://www.rba.gov.au/guessed", cache_dir=tmp_path)
    assert not first.ok and not second.ok and len(live) == 1
    assert second.note.startswith("HTTP 404 (remembered from a fetch")
    # a refusal or a one-off error is not remembered
    assert rf.failure_kind("refused: private address") is None and rf.failure_kind("HTTP 404") == "gone"


def _pm(yes):
    return {"kind": "tool", "tool": "prediction_markets", "args": {"query": "recession"},
            "result": {"events": [{"title": "US recession in 2026? (2.8% GDP threshold)", "volume": 2800,
                                   "markets": [{"outcome": "Yes", "yes": yes}]}]}}


def test_a_probability_cited_to_kalshi_must_be_a_price_kalshi_printed():
    hist = [_pm(0.015)]
    bad = grounding.source_clause_mismatches("Markets price a 2.8% recession probability (Kalshi), well below the "
                                             "model's 11.7%.", hist)
    assert [b[0] for b in bad] == ["2.8%"]                   # titles and volumes are not prices; the model's figure is apart
    assert grounding.source_clause_mismatches("Kalshi prices a 1.5% recession probability.", hist) == []


def test_a_market_path_needs_the_forward_view_not_the_past_decisions():
    mb = {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "au_cash_rate"},
          "result": {"implied_forwards": [{"tenor": "3m", "rate": 4.72}], "target": 4.85,
                     "recent_decisions": [{"from": 4.35, "to": 4.60}, {"from": 4.60, "to": 4.85}]}}
    bad = grounding.source_clause_mismatches("ASX futures imply 4.85% now and 4.35% by Jun 2027; bank bills 3m 4.72%.", [mb])
    assert [b[0] for b in bad] == ["4.35%"]


def test_ids_tenors_and_urls_are_not_figures_here():
    hist = [_pm(0.015)]
    line = "Kalshi (step 67, sub-agent a13, S12) over 30-day and 6m tenors, https://kalshi.com/markets/rec-2026 at 1.5%."
    assert grounding.source_clause_mismatches(line, hist) == []


def test_the_scenario_total_message_names_the_limit_it_enforces():
    import pytest
    from prophet_agent.forecast import scenarios as sc
    with pytest.raises(ValueError) as exc:
        sc.validate([{"name": "A", "probability": 0.6, "shift_pct": -5, "evidence": "https://example.org/a"}, {"name": "B", "probability": 0.38, "shift_pct": 5, "evidence": "https://example.org/b"}], 12, None)
    msg = str(exc.value)
    assert f"at most {sc.MAX_SCENARIO_TOTAL:.2f} together" in msg and f"at least {sc.BASE_FLOOR:.2f}" in msg


def _cfg(end):
    from prophet_agent.runtime.goal import GoalConfig
    return GoalConfig(max_iterations=end, depth=1)


def _research_tools():
    names = ("web_research", "web_fetch", "web_search", "download_web_data", "driver_map", "read_observation",
             "sandbox_python", "notes", "event_calendar")
    return {n: object() for n in names}


def test_a_researcher_that_recorded_nothing_is_offered_only_recording_tools_near_its_end():
    from prophet_agent.runtime import goal as g
    reads = [{"kind": "tool", "tool": "web_research", "args": {}, "result": {}} for _ in range(6)]
    cfg = _cfg(20)
    tools, note = g._record_focus(reads, _research_tools(), cfg, 5)
    assert note == "" and "web_research" in tools                     # early on, nothing changes
    tools, note = g._record_focus(reads, _research_tools(), cfg, cfg.end - 3)
    assert set(tools) <= set(g.RECORD_TOOLS) and "driver_map" in tools and note.startswith("Record now: 3 steps")
    refused = reads + [{"kind": "evaluation", "verdict": "not_met"}]
    assert "web_fetch" not in g._record_focus(refused, _research_tools(), cfg, 5)[0]     # a refused finish narrows at once
    recorded = reads + [{"kind": "tool", "tool": "driver_map", "args": {"action": "record"}, "result": {"ok": True}}]
    assert "web_research" in g._record_focus(recorded, _research_tools(), cfg, cfg.end - 1)[0]
    seeded = [{**h, "seeded": True} for h in refused]                  # the lead's history seeded in does not count
    assert "web_research" in g._record_focus(seeded, _research_tools(), cfg, 5)[0]


def test_a_retry_researcher_gets_no_search_or_fetch_tool():
    from prophet_agent.runtime import goal as g
    from prophet_agent.research import driver_families as dfam
    goal = "Find the S&P 500 index from public sources and forecast it month by month over the next 2 years"
    tools = {n: object() for n in (*dfam.DIMENSION_TOOLS, "read_observation", "sandbox_python")}
    calls = [{"kind": "tool", "tool": "official_series", "args": {}, "result": {}} for _ in range(g.DIMENSION_AFTER_CALLS)]
    first = g._dimension_step(goal, calls, tools, set())
    assert first and "web_research" in first["tools"]
    lane = {"kind": "subagent", "auto": first["auto"], "evidence": []}          # it recorded nothing
    retry = g._dimension_step(goal, calls + [lane], tools, set())
    assert retry["auto"] == first["auto"] + "#retry"
    assert not set(retry["tools"]) & set(g.FETCH_TOOLS) and {"driver_map", "read_observation"} <= set(retry["tools"])


def test_driver_scan_lines_carry_the_last_value_and_a_halved_horizon():
    import importlib
    dst = importlib.import_module("prophet_agent.tools.driver_scan_tool")
    assert dst._last_value([("2026-12-05", "2.18")]) == 2.18 and dst._last_value([("2026-12-05", ".")]) is None
    drv = {"family": "real_rates", "label": "US 10-year real yield", "id": "DFII10", "points": 120, "from": "2016-12-31",
           "to": "2026-11-30", "data_last": "2026-12-07", "last_value": 2.18, "horizon_scored": 30, "change_corr": -0.3,
           "direction": "down", "url": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10",
           "verdict": {"decision": "no evidence", "mase_gain_pct": 0.4, "wins": 5, "folds": 12}}
    line = dst.observe({"drivers": [drv], "horizon_requested": 60})["drivers"][0]
    assert "last 2.18 on 2026-12-07" in line and "halved from 60" in line and "not shown at 60" in line
    assert "halved" not in dst.observe({"drivers": [drv], "horizon_requested": 30})["drivers"][0]


def _pack_with_weights(weights):
    centre = {"rule": "combination", "weights": weights, "band": {"coverage_scored": 0.76, "calibration": {"windows": 106}}}
    return {"kind": "tool", "tool": "forecast_report", "args": {"centre": "combination"},
            "result": {"forecast": {"centre": centre}}}


def test_a_driver_built_member_of_the_centre_is_named_in_the_accuracy_paragraph():
    from prophet_agent.runtime import contracts as C
    pack = _pack_with_weights([{"name": "naive", "kind": "rule", "weight": 0.5},
                               {"name": "real_yield_dollar_model", "kind": "structural", "weight": 0.1836},
                               {"name": "climatology", "kind": "structural", "weight": 0.2},
                               {"name": "positioning_model", "kind": "structural", "weight": 0.004}])
    assert C._driver_members([pack]) == [("real_yield_dollar_model", 0.1836)]
    bt = {"kind": "tool", "tool": "backtest_series", "args": {}, "result": {"ok": True}}
    text = C.trust_statement([bt, pack])
    if text:           # the paragraph needs a full backtest record; the sentence rides on it
        assert "real_yield_dollar_model 18%" in text and "different model" in text
    assert C._driver_members([_pack_with_weights([{"name": "naive", "kind": "rule", "weight": 1.0}])]) == []


def test_a_probability_beside_a_score_is_not_read_as_a_score():
    from prophet_agent.runtime import contracts as C
    obs = [{"kind": "tool", "tool": "backtest_series", "args": {}, "result": {"ok": True}, "full": {"brier": 0.2153}}]
    assert C._scores_match("The Brier score was 0.2153, and the recession probability is 0.117.", obs) == []
    bad = C._scores_match("The Brier score was 0.31.", obs)
    assert bad and bad[0]["name"] == "answer_scores_match"            # a real misquote is still caught


def test_a_refitted_scenario_keeps_what_was_stated():
    import importlib
    ft = importlib.import_module("prophet_agent.tools.fundamentals_tool")
    src = __import__("inspect").getsource(ft.fit_scenario_args)
    assert '"stated_probability": s["stated_probability"]' in src


def test_uncovered_dimensions_start_together_each_with_its_own_tag():
    from prophet_agent.runtime import goal as g
    from prophet_agent.research import driver_families as dfam
    goal = "Find the S&P 500 index from public sources and forecast it month by month over the next 2 years"
    tools = {n: object() for n in (*dfam.DIMENSION_TOOLS, "read_observation", "sandbox_python")}
    calls = [{"kind": "tool", "tool": "official_series", "args": {}, "result": {}} for _ in range(g.DIMENSION_AFTER_CALLS)]
    plan = g._dimension_step(goal, calls, tools, set())
    assert plan["action"] == "delegate" and len(plan["tasks"]) == g.DIMENSION_PARALLEL
    autos = [t["auto"] for t in plan["tasks"]]
    assert len(set(autos)) == len(autos) and all(a.startswith("dimension:") for a in autos) and plan["auto"] == autos[0]
    specs = g._specs(plan)
    assert len(specs) == len(autos) and all(sp["agent_type"] == "researcher" and "driver_map" in sp["tools"] for sp in specs)
    delegated = [{"kind": "subagent", "agent_id": f"a{k}"} for k in range(len(autos))] + [{"kind": "delegate"}]
    g._tag_auto(delegated, plan)
    assert [d.get("auto") for d in delegated[:-1]] == autos and "auto" not in delegated[-1]
    # after that step the dimensions are sent; the next gaps start, not the same ones again
    sent = [{"kind": "subagent", "auto": a, "evidence": [{"kind": "tool", "tool": "driver_map",
                                                         "args": {"action": "record"}, "result": {"ok": True}}]} for a in autos]
    nxt = g._dimension_step(goal, calls + sent, tools, set())
    assert nxt is None or not set(t["auto"] for t in nxt.get("tasks", [nxt])) & set(autos)


def test_the_dead_host_count_is_exact_when_researchers_fetch_side_by_side():
    from concurrent.futures import ThreadPoolExecutor
    import pytest
    from prophet_agent.tools import refuse_walled_hosts
    calls = []

    def fetch(args, key):
        calls.append(1)
        return {"ok": False, "note": "fetch failed: ConnectTimeout"}
    guarded = refuse_walled_hosts(fetch)

    def one(k):
        try:
            guarded({"url": f"https://slow.example.org/{k}"}, f"k{k}")
        except ValueError:
            pass
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(one, range(40)))
    with pytest.raises(ValueError, match="did not answer"):
        guarded({"url": "https://slow.example.org/after"}, "kz")


def test_a_per_cent_bound_on_probability_mass_is_not_a_withheld_total():
    for line in ("- Judgement probabilities capped (base case ≥50%, each ≤10%, total ≤25%, divergence ≤0.05 nats).",
                 "- Scenario probabilities for Fed policy are judgement‑capped (5% each, 10% total);",
                 "The scenario weights add to a total of 25% at most."):
        assert grounding.claimed_totals(line) == [], line
    assert grounding.claimed_totals("Total demand over the horizon is 4,820 units.")      # a real total is still claimed


def test_driver_transmission_names_the_numbers_and_evidence_it_could_not_trace():
    from prophet_agent.runtime import driver_quality as dq
    t = {"untraced_sizes": ["commodities_energy"],
         "untraced_detail": [{"family": "commodities_energy", "numbers": ["0.25", "0.5"],
                              "evidence": "sub-agent a16 report, source S115"}]}
    text = dq._untraced_text(t)
    assert "commodities_energy" in text and "0.25, 0.5 is not in the text of 'sub-agent a16 report, source S115'" in text
    assert "URL or step" in text
    assert dq._untraced_text({"untraced_sizes": ["a", "b"]}) == "a, b"       # records without detail keep the old wording



def test_a_magnitude_with_no_figure_is_named_as_unsized_not_untraced():
    """Round 20261210-234611 (AURATE): "Not quantified in source" read back as "no figure is not in the text of ..."."""
    from prophet_agent.runtime import driver_quality as dq
    t = {"untraced_sizes": ["commodities_energy"],
         "untraced_detail": [{"family": "commodities_energy", "numbers": [], "size": "Not quantified in source",
                              "evidence": "https://www.rba.gov.au/publications/smp/2026/nov/"}]}
    text = dq._untraced_text(t)
    assert "no figure is not in the text" not in text
    assert "magnitude 'Not quantified in source' gives no figure" in text and "size another family" in text

def test_the_end_of_horizon_range_is_replaced_not_the_first_step_range(monkeypatch):
    from prophet_agent.runtime import prediction_quality as pq
    monkeypatch.setattr(pq, "_delivered_band", lambda h: (1.747, 7.569))
    text = ("The RBA cash rate target is forecast with a 10-90% range of **4.60% to 5.08%** at the first step and "
            "**4.60% to 5.08%** at the five-year horizon.")
    out = pq.replace_band(text, [])
    assert "4.60% to 5.08%** at the first step" in out
    assert "1.75" in out and "7.57" in out and out.count("4.60% to 5.08%") == 1


def test_a_range_over_the_next_year_is_not_a_first_step_range(monkeypatch):
    from prophet_agent.runtime import prediction_quality as pq
    monkeypatch.setattr(pq, "_delivered_band", lambda h: (1.747, 7.569))
    out = pq.replace_band("Over the next year the range is 3.0% to 4.0%.", [])
    assert out == "Over the next year the range is 1.7% to 7.6%."


def test_market_scope_reads_a_day_between_month_and_year():
    from prophet_agent.runtime import prediction_quality as pq
    assert pq._market_scope("following the Fed's Jan 27, 2027 meeting") == ("month", 1, 2027)
    assert pq._market_scope("after the 27 Jan 2027 meeting") == ("month", 1, 2027)
    assert pq._market_scope("after the Jan 2027 meeting") == ("month", 1, 2027)
    assert pq._market_scope("in 2027") == ("year", 2027)


def _kalshi_history(scenario):
    event = {"title": "Fed funds rate after Jan 2027 meeting?", "url": "https://kalshi.com/markets/kxfed#KXFED-27JAN",
             "exclusive": False, "coherent": True,
             "markets": [{"ends": "2027-01-27", "label": "Above 4.25%", "thin": False, "volume": 8863, "yes": 0.685,
                          "question": "Will the upper bound of the federal funds rate be above 4.25% following the Fed's "
                                      "Jan 27, 2027 meeting?"}]}
    return [{"kind": "tool", "step": 10, "tool": "prediction_markets", "args": {}, "result": {"events": [event]},
             "full": {"events": [event]}},
            {"kind": "tool", "step": 11, "tool": "scenario_forecast", "result": {"ok": True},
             "args": {"scenarios": [scenario]}}]


def test_the_at_or_below_side_of_an_above_contract_is_traced_as_its_complement():
    """Round 20261210-081520 (GOLD): 'at or below 4.25%' at 0.315 from Kalshi 'Above 4.25%: 68.5%' was refused."""
    from prophet_agent.runtime import prediction_quality as pq
    base = {"name": "Fed funds rate at or below 4.25% after 27 Jan 2027 meeting", "probability": 0.315,
            "probability_source": "market", "evidence": "prediction_markets step 10 (Kalshi 'Above 4.25%: 68.5%')"}
    ok = pq.check_market_probability(_kalshi_history(base))
    assert ok is not None and ok["ok"] is True
    wrong_level = {**base, "name": "Fed funds rate at or below 4.50% after 27 Jan 2027 meeting"}
    assert pq.check_market_probability(_kalshi_history(wrong_level))["ok"] is False
    wrong_price = {**base, "probability": 0.15}
    assert pq.check_market_probability(_kalshi_history(wrong_price))["ok"] is False


def test_a_limit_percentage_is_not_a_teams_probability():
    """Round 20261210-081520 (EPL): 'all title contenders remain under 70% UEFA limit' was read as 70% for Man City."""
    from prophet_agent.runtime import contracts
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"ok": True},
           "full": {"teams": [{"team": "Man City", "title": 0.222, "top4": 0.941, "relegation": 0.0}]}}
    line = ("Manchester City sanctions timing assumes no in-season deduction. SCR compliance assumes all title contenders "
            "remain under 70% UEFA limit.")
    assert contracts._team_probabilities(line, [sim]) == []
    bad = "Manchester City title probability 70%."
    assert contracts._team_probabilities(bad, [sim])


def test_a_series_length_in_years_is_a_difference_of_two_stored_dates():
    """Round 20261210-081520 (SPX 6bf65e64): 'trending upward over 155 years' for a series 1871-01 to 2026-11 was held unverified."""
    from prophet_agent.runtime import grounding
    hist = [{"kind": "tool", "tool": "official_series", "args": {},
             "result": {"first": "1871-01-01", "last": "2026-11-01", "points": 1871, "grain": "monthly"}}]
    assert "155" not in grounding.unverified("The series is non-stationary, trending upward over 155 years.", hist, "g")
    assert "99" in grounding.unverified("The series is non-stationary, trending upward over 99 years.", hist, "g")
    assert "155" in grounding.unverified("The series is non-stationary, trending upward over 155 years.", [], "g")


def test_a_dimension_researcher_is_told_how_many_files_it_may_download():
    """Round 20261210-085241 (SPX): one researcher took five of the mission's ten files; the lead's and the others' were refused."""
    from prophet_agent.research import driver_families as dfam
    brief = dfam.dimension_brief("Find the S&P 500 index from the series", "equity_index", "economic")
    assert brief is not None and "at most two files" in brief["constraints"] and "ten files" in brief["constraints"]


def test_a_page_that_came_back_unchanged_three_times_is_not_fetched_again():
    """Round 20261210-093309 (AURATE): one archived page was fetched eight times and returned the same 2,015 characters."""
    import pytest
    from prophet_agent import tools
    pages = {"a": {"ok": True, "sha256": "x" * 64, "chars": 2015}, "b": {"ok": True, "sha256": "y" * 64, "chars": 900}}
    calls = []

    def fetch(args, key):
        calls.append(args["url"])
        return dict(pages[args["url"]])

    run = tools.refuse_walled_hosts(fetch)
    for _ in range(tools.SAME_PAGE_FETCHES):
        run({"url": "a"}, "k")
    with pytest.raises(ValueError, match="same page"):
        run({"url": "a"}, "k")
    assert calls.count("a") == tools.SAME_PAGE_FETCHES
    pages["b"] = {"ok": True, "sha256": "z" * 64, "chars": 950}          # a page that changes between fetches is still fetched
    for _ in range(5):
        run({"url": "b"}, "k")
        pages["b"] = {"ok": True, "sha256": str(len(calls)).rjust(64, "0"), "chars": 950}
    assert calls.count("b") == 5


def test_a_capped_rule_percentage_and_its_parenthetical_are_not_team_probabilities():
    """Round 20261210-103719 (EPL 5147b305): 'squad costs capped at 85% of revenue (70% for Champions League clubs)'."""
    from prophet_agent.runtime import contracts
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"ok": True},
           "full": {"teams": [{"team": "Man City", "title": 0.228, "top4": 0.943, "relegation": 0.0}]}}
    rule = ("- **Regulation & finance**: SCR replaces PSR from 2026/27, Man City squad costs capped at 85% of revenue "
            "(70% for Champions League clubs).")
    assert contracts._team_probabilities(rule, [sim]) == []
    assert contracts._team_probabilities("Man City title probability 85%.", [sim])
    assert contracts._team_probabilities("Man City squad costs are high and the simulated chance of the title is 85%.", [sim])


def test_a_draw_share_in_a_driver_row_is_not_a_team_probability():
    from prophet_agent.runtime import contracts
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"ok": True},
           "full": {"teams": [{"team": "Chelsea", "title": 0.01, "top4": 0.4, "relegation": 0.0}]}}
    row = "| chance quality | economic | none | Chelsea 1.83 average margin, 30% draws (4th highest in the league) |"
    assert contracts._team_probabilities(row, [sim]) == []
    assert contracts._team_probabilities("Chelsea top four chance 30%.", [sim])


def test_a_refused_market_label_carries_the_call_that_fits_and_changes_nothing():
    """Round 20261210-112931 (GOLD, SPX): five refusals in words, no corrected call. The refusal now carries the call; the
    harness still does not relabel (owner rule 2026-12-09): the stored scenario_forecast is untouched and no call is made."""
    from prophet_agent.runtime import goal, prediction_quality as pq
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'step': 1, 'args': {}, 'result': {'source': 'Kalshi', 'events': [
        {'title': 'Fed funds rate after Jan 2027 meeting', 'markets': [
            {'label': 'Above 3.25%', 'question': 'Above 3.25%', 'yes': .97, 'thin': False}]}]}}
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'step': 2, 'result': {'forecast': {}}, 'args': {'pack': 'p1', 'scenarios': [{
        'name': 'Fed cuts faster than priced', 'probability': .25, 'probability_source': 'market',
        'evidence': 'prediction_markets step 1 (Kalshi fed funds)', 'shift_pct': 8}]}}
    history = [market, call]
    assert not pq.check_market_probability(history)['ok']
    hint = pq.market_fix_hint(history)
    assert 'scenario_forecast call that fits' in hint and '"probability_source":"judgement"' in hint
    assert '"name":"Fed cuts faster than priced"' in hint and '"pack":"p1"' in hint
    assert call['args']['scenarios'][0]['probability_source'] == 'market'          # nothing was rewritten
    assert pq.market_source_fix(history) is None                                    # the strict rule still holds the harness back
    assert goal._market_hint(history).startswith(' A scenario_forecast call')
    # no refused label, no hint
    assert pq.market_fix_hint([market]) == '' and goal._market_hint([market]) == ''


def test_the_plan_after_a_refused_finish_is_asked_without_finish_on_offer():
    """Round 20261210-134749 (GOLD, AURATE): the lead answered finish three to six times after refusals. One plan per refusal,
    at most two refusals, is asked without finish; a plan after a tool call, or after the third refusal, may finish."""
    from prophet_agent.runtime import goal

    class Brain:
        def __init__(self):
            self.actions = []

        def decide(self, messages, schema, purpose):
            self.actions.append(schema["properties"]["action"]["enum"])
            return {"action": "finish", "rationale": "x"}

    refused = {"kind": "evaluation", "verdict": "not_met", "missing": "fix it"}
    tool = {"kind": "tool", "tool": "web_search", "args": {}, "result": {}}
    memo = goal.Memo() if hasattr(goal, "Memo") else None

    def asked(history, nested=False):
        brain = Brain()
        goal._decide_plan(brain, "g", {}, history, memo, "", "", finish_now=False, out_of_calls=False, nested=nested)
        return brain.actions[0]

    assert "finish" not in asked([tool, refused])
    assert "finish" in asked([tool, refused, tool])                       # a call since the refusal
    assert "finish" in asked([refused, tool, refused, tool, refused])    # the third refusal: finish is offered again
    assert "finish" in asked([tool, refused], nested=True)                # a sub-agent is not changed


def test_an_r_squared_in_a_driver_row_is_not_an_rps_score():
    """Round 20261210-141958 (EPL bae7aab4): "r² 0.62 at 10 matches predicting final 28" was read as an RPS score."""
    from prophet_agent.runtime import contracts
    stored = [{"kind": "tool", "tool": "league_backtest", "args": {}, "result": {"rps": [0.216, 0.231]}}]
    row = "| Economic | Chance quality | r² 0.62 at 10 matches predicting final 28 (ESPN) | Validates the xG weight in the RPS test |"
    assert contracts._scores_match(row, stored) == []
    assert contracts._scores_match("The model scores 0.62 on RPS at 10 matches.", stored)      # a real misquote still fails
    assert contracts._scores_match("The model's RPS is 0.216.", stored) == []


def test_a_judgement_budget_percentage_is_not_a_claimed_total():
    """Round 20261210-155746 (GOLD e873d2db): "(total judgement budget 25%)" was read as the withheld total of a level."""
    from prophet_agent.runtime import grounding
    line = "- Judgement probabilities are **capped at 6.8% each** (total judgement budget 25%) because no scored record exists."
    assert grounding.claimed_totals(line) == []
    assert grounding.claimed_totals("The total gold sold over the year is 4,200 tonnes.")      # a real total claim still counts


def test_a_carried_file_opens_at_the_carry_path_as_well_as_by_its_name():
    """Round 20261210-172853 (SPX): ten cells opened in/carried/out/series_official.json after carrying out/series_official.json."""
    import uuid

    from prophet_agent.tools.sandbox_tool import sandbox_python_tool

    tool = sandbox_python_tool()
    first = tool.fn({"code": "import json\njson.dump({'ok': 1}, open('out/series_official.json', 'w'))\n"}, uuid.uuid4().hex)
    assert first["ok"], first["stderr"]
    carry = [{"run_id": first["run_id"], "file": "out/series_official.json"}]
    code = ("import json\nprint(json.load(open('in/carried/out/series_official.json'))['ok'], "
            "json.load(open('in/carried/series_official.json'))['ok'])\n")
    second = tool.fn({"code": code, "carry": carry}, uuid.uuid4().hex)
    assert second["ok"], second["stderr"]
    assert second["stdout"].strip() == "1 1"
    assert "carried_as" not in second
