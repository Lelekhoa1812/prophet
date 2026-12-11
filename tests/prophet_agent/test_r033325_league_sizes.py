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
