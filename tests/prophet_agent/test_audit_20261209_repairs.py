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
