"""Consolidation 2026-12-20: every domain is routable, every family has an explicit dimension, a goal that names two domains
researches both, awards have a domain, and docs/prophet/DRIVER_DOMAINS.md is generated from the registry so it cannot drift."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from prophet_agent.research import driver_families as d

ROOT = Path(__file__).resolve().parents[2]

GOLDEN = {  # one goal that must route to each domain, in the words a person types
    "sports_league": "Who wins the Premier League 2026/27", "tournament_sport": "Forecast Wimbledon winner", "crypto": "Forecast Bitcoin",
    "housing": "Forecast Sydney house prices", "single_stock": "Forecast Tesla stock price", "policy_rate": "Forecast the RBA cash rate",
    "labour_market": "Forecast US unemployment", "inflation": "Forecast UK CPI inflation", "public_finance": "Forecast the budget deficit",
    "growth": "Forecast Australia GDP growth", "bond_yield": "Forecast the US 10-year Treasury yield", "precious_metal": "Forecast gold",
    "equity_index": "Forecast the S&P 500", "currency": "Forecast AUD/USD", "commodity": "Forecast Brent crude", "nature_health": "Forecast rainfall",
    "business_ops": "Forecast weekly orders", "awards": "Forecast the Oscars best picture winner", "election": "Forecast the next general election",
    "general": "Forecast the meta game of chess",
}


def test_every_domain_has_a_golden_goal_and_is_in_order():
    assert set(GOLDEN) == set(d.DOMAINS)
    assert set(d.ORDER) | {"general"} == set(d.DOMAINS) and len(set(d.ORDER)) == len(d.ORDER)


@pytest.mark.parametrize("domain", sorted(GOLDEN))
def test_golden_goal_routes_to_its_domain(domain):
    assert d.detect(GOLDEN[domain]) == domain


def _strict(key):
    if key in d.DIMENSION:
        return d.DIMENSION[key]
    return next((dim for word, dim in d._OTHER_DIMENSION if word in key), None)


LEAGUE_KEYS = {"multi_season_strength", "chance_quality", "squad_and_transfers", "management", "fixture_load"}


def test_every_family_has_an_explicit_dimension_except_a_leagues_own():
    missing = {(n, f["key"]) for n, s in d.DOMAINS.items() for f in s["families"] if _strict(f["key"]) is None and f["key"] not in LEAGUE_KEYS}
    assert not missing, missing


def test_every_family_is_in_the_dimension_table_the_gate_reads():
    # 2026-12-22: business_ops' regulation_policy passed the word-match check above ("regulat") but was not in DIMENSION, which
    # dimension_gaps reads with no fallback, so a business goal was never asked for its political dimension.
    missing = {(n, f["key"]) for n, s in d.DOMAINS.items() for f in s["families"]
               if f["key"] not in d.DIMENSION and f["key"] not in LEAGUE_KEYS}
    assert not missing, missing


def test_a_business_goal_with_no_political_reading_has_a_political_gap():
    gaps = dict(d.dimension_gaps("business_ops", ["demand_drivers", "capacity_supply", "geopolitics", "customer_behaviour"]))
    assert gaps.get("political") == ["regulation_policy"]


def test_every_domain_but_a_league_covers_the_five_dimensions():
    for n, s in d.DOMAINS.items():
        if n != "sports_league":
            assert set(d.REQUIRED_DIMENSIONS) <= {d.dimension_of(f["key"]) for f in s["families"]}, n


def test_family_keys_are_unique_inside_a_domain():
    for n, s in d.DOMAINS.items():
        keys = [f["key"] for f in s["families"]]
        assert len(keys) == len(set(keys)), n


@pytest.mark.parametrize("goal,primary,secondary", [
    ("Will the RBA raise the cash rate before the federal election", "policy_rate", "election"),
    ("How will US tariffs affect the S&P 500 and the Australian dollar", "equity_index", "currency"),
    ("Forecast iron ore price and BHP shares", "single_stock", "commodity"),
    ("Forecast house prices and the budget deficit of Australia", "housing", "public_finance"),
])
def test_a_goal_naming_two_domains_researches_both(goal, primary, secondary):
    assert d.detect(goal) == primary and secondary in d.detect_all(goal)
    p = d.plan(goal)
    assert p["domain"] == primary and secondary in p["secondary"]
    own = {f["key"] for f in d.DOMAINS[primary]["families"]}
    added = [f for f in p["families"] if f["family"] not in own]
    assert 1 <= len(added) <= 8
    assert len({f["family"] for f in p["families"]}) == len(p["families"])
    assert all(f["queries"] for f in p["families"])
    assert p["minimum"] == d.DOMAINS[primary]["minimum"]


def test_a_goal_naming_one_domain_is_unchanged_and_an_explicit_domain_is_not_widened():
    assert d.plan("Forecast the RBA cash rate")["secondary"] == []
    assert d.plan("Forecast the RBA cash rate before the election", "policy_rate")["secondary"] == []


def test_awards_are_researched_through_precursors_voters_and_odds():
    keys = {f["key"] for f in d.DOMAINS["awards"]["families"]}
    assert {"precursor_results", "voting_body_rules", "critics_reception", "market_odds"} <= keys
    for goal in ("Forecast the Oscars best picture winner", "Forecast the Grammy album of the year", "Forecast the Nobel Prize in Economics",
                 "Forecast the Eurovision winner", "Forecast the Ballon d'Or", "Forecast the Booker Prize"):
        assert d.detect(goal) == "awards", goal


def test_the_driver_domains_reference_is_generated_from_the_registry_and_current():
    script = ROOT / "scripts" / "gen_domain_doc.py"
    out = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True, cwd=ROOT,
                         env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"})
    assert out.returncode == 0, out.stdout + out.stderr
    text = (ROOT / "docs" / "prophet" / "DRIVER_DOMAINS.md").read_text(encoding="utf-8")
    for name in d.DOMAINS:
        assert re.search(rf"^## `{name}`", text, re.M), name


def test_recording_a_family_of_the_second_domain_keeps_its_own_key_and_dimension():
    from prophet_agent.tools.fundamentals_tool import _driver_map
    goal = "Will the RBA raise the cash rate before the federal election"
    plan = _driver_map({"action": "plan", "target": goal}, "k")
    extra = [f["family"] for f in plan["families"] if f["family"] not in {x["key"] for x in d.DOMAINS["policy_rate"]["families"]}]
    assert extra, "the plan names families of the election domain"
    out = _driver_map({"action": "record", "target": goal, "findings": [
        {"family": extra[0], "signal": "x", "kind": "researched", "direction": "up", "effect": "y", "evidence": "https://a.example/x"}]}, "k")
    assert out["findings"][0]["family"] == extra[0], out["findings"][0]["family"]
    # an explicit domain does not widen what is accepted
    out = _driver_map({"action": "record", "target": goal, "domain": "policy_rate", "findings": [
        {"family": extra[0], "signal": "x", "kind": "researched", "direction": "up", "effect": "y", "evidence": "https://a.example/x"}]}, "k")
    assert out["findings"][0]["family"] == "other:" + extra[0]


def test_the_domains_added_since_the_first_hints_have_their_own_size_hint():
    from prophet_agent.runtime import driver_quality as q
    added = {"election", "tournament_sport", "awards", "nature_health", "business_ops", "public_finance"}
    assert added <= set(q._SIZE_HINT), sorted(added - set(q._SIZE_HINT))
    assert all("counter" in q._SIZE_HINT[n] for n in added), "every hint names the counter reading"
