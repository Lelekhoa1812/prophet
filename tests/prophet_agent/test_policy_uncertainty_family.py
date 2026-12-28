"""Macro research plans must name policy uncertainty as its own political family.

The US EPU scan series is labelled policy_uncertainty. If the domain catalogue still folds that into geopolitics, the
planner is pointed at wars and sanctions when the measured driver is domestic policy uncertainty.
"""
from prophet_agent.research.driver_families import DOMAINS

MACRO = ("policy_rate", "labour_market", "inflation", "growth", "bond_yield", "equity_index", "housing")


def test_macro_domains_name_policy_uncertainty_as_its_own_family():
    missing = [name for name in MACRO
               if not any(f.get("key") == "policy_uncertainty" for f in DOMAINS[name]["families"])]
    assert missing == []
