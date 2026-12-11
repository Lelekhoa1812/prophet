"""Round 20261212-033325 (EPL ca923a4c): every tested league family cited "simulate_season step N"; the size check read text only,
and its remedy named elasticities and policy rules, so the lead re-recorded eight families twice without a magnitude."""
from __future__ import annotations

from prophet_agent.runtime import driver_quality as dq

GOAL = "Research who can win the English Premier League in the 2026/27 season and forecast the points path"


def _history(evidence="simulate_season step 1", magnitude="-0.08 log goals per match for Fulham"):
    sim = {"kind": "tool", "tool": "simulate_season", "step": 1, "args": {"season": "2627"},
           "result": {"ok": True, "availability": {"Fulham": -0.08, "Sunderland": -0.08}, "matchdays": 6,
                      "finishing": [{"club": "Brentford", "gap": 12.3, "xg_diff": 0.7}]}}
    rec = {"kind": "tool", "tool": "driver_map", "step": 2,
           "args": {"action": "record", "target": "EPL 2026/27", "domain": "sports_league", "findings": [
               {"family": "availability", "signal": "FPL availability for the next six matchdays", "kind": "tested",
                "direction": "down", "effect": "missing players lower a club's expected goals", "evidence": evidence,
                "magnitude": magnitude, "lag": "next six matchdays",
                "counter": "the market prices Fulham no lower after the injury news"}]},
           "result": {"ok": True, "coverage": {}}}
    return [sim, rec]


def test_a_size_printed_by_the_step_the_finding_cites_counts():
    t = dq.transmission(_history(), GOAL)
    assert t["families_sized"] == ["availability"] and t["families_countered"] == ["availability"]


def test_a_size_the_cited_step_does_not_print_still_does_not_count():
    t = dq.transmission(_history(magnitude="-0.30 log goals per match for Fulham"), GOAL)
    assert t["families_sized"] == [] and t["untraced_sizes"] == ["availability"]


def test_the_league_remedy_names_the_simulation_output_not_a_policy_rule():
    c = dq.check_transmission(_history(), GOAL)
    assert not c["ok"] and "simulate_season" in c["detail"] and "availability adjustment" in c["detail"]
    assert "policy rule" not in c["detail"]


def test_a_band_only_scenario_is_refused_with_what_to_do_instead():
    # Round 20261212-054142 (SPX 1be29e39): shift_pct 0 with band_scale 1.3 was re-sent unchanged and the run ended stalled.
    import pytest
    from prophet_agent.forecast import scenarios
    epu = {"name": "Elevated policy uncertainty", "probability": 0.3, "shift_pct": 0, "band_scale": 1.3,
           "evidence": "risk_regime step 32"}
    with pytest.raises(ValueError, match="Leave this scenario out and send the others"):
        scenarios.validate([epu], 24, None, [100.0] * 24)
    with pytest.raises(ValueError, match="a shift of 0 moves nothing"):
        scenarios.validate([dict(epu, band_scale=1)], 24, None, [100.0] * 24)


def test_a_full_file_budget_names_the_files_held_and_another_route(tmp_path):
    # Round 20261212-062633 (EPL 3e4ba108): four refused downloads of the same file and the run ended stalled.
    import pytest
    from prophet_agent.tools import opendata_tools as od
    live = od.LiveMounts({f"E0_{i}.csv": tmp_path / f"{i}.csv" for i in range(od.MAX_MISSION_FILES)})
    with pytest.raises(ValueError) as e:
        od._room(live)
    assert "in/E0_0.csv" in str(e.value) and "web_fetch" in str(e.value) and "Do not ask for a download again" in str(e.value)


def test_a_decade_beside_the_scan_dates_spans_its_ten_years(tmp_path, monkeypatch):
    # Round 20261212-071515 (AURATE bda1b3b1): "the 1990s" beside the scan's 1992 break was read as a shift in 1990.
    import json
    from prophet_agent.runtime import contracts
    run = tmp_path / "r1" / "out"
    run.mkdir(parents=True)
    breaks = [{"at": d} for d in ("1992-04-30", "2008-12-31", "2013-08-31", "2023-02-28")]
    (run / "scan.json").write_text(json.dumps({"findings": [{"id": "changepoints.level_shift", "severity": "minor",
                                                             "evidence": {"breaks": breaks}}]}))
    obs = [{"kind": "tool", "tool": "sandbox_python", "result": {"run_id": "r1", "outputs": ["out/scan.json"]}}]
    ok = "- A level shift in the 1990s (easing cycle) and one in 2008 were detected by the scan."
    assert not [c for c in contracts._scan_contradictions(ok, obs, tmp_path) if c["name"] == "answer_shift_dates_match"]
    bad = "- A level shift in the 1970s was detected by the scan."
    assert [c for c in contracts._scan_contradictions(bad, obs, tmp_path) if c["name"] == "answer_shift_dates_match"]


def test_a_stated_zero_count_of_xg_is_not_a_claim_of_use():
    # Round 20261212-071515 (EPL 29cb3542).
    from prophet_agent.runtime import prediction_quality as pq
    sim = {"kind": "tool", "tool": "simulate_season",
           "result": {"ok": True, "sport": "football", "settings": {"signals": {"history_matches": 994, "xg": 0, "market": 994}}}}
    ok = "- History: three prior seasons (994 matches with goals and bookmaker prices; 0 xG pairs) from football-data.co.uk."
    assert pq.check_league_claims(ok, [sim]) is None
    bad = "- The ratings were fitted with expected goals and bookmaker prices."
    assert pq.check_league_claims(bad, [sim])["ok"] is False
