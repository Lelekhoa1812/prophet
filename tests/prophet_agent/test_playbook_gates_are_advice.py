"""Workflow gates in the playbooks are advice, not orders (2026-12-29 audit).

A playbook may say what a fact check requires (never guess a code, never retype a number, never ignore the loader's
report). It may not turn the usual first move into a gate the planner cannot weigh: "Call X first", "Do not model before
the profile is recorded", "Before the steps above, run the scan". Those stay in the planner's reasoning as options.
"""
from prophet_agent.skills import read_skill


def test_search_open_data_is_the_usual_route_not_a_gate():
    text = read_skill("data_sources")
    assert "search_open_data" in text
    assert "Call search_open_data first" not in text
    assert "lists datasets" in text
    # the fact check stays
    assert "never guess it" in text and "a 404 means the code does not exist" in text


def test_profile_playbook_records_the_profile_without_forbidding_a_model_step():
    text = read_skill("profile_data")
    assert "Do not model before the profile is recorded" not in text
    assert "Record the profile in the ledger" in text
    # the checks stay
    assert "Do not drop series silently" in text
    assert "Do not ignore the loader's report" in text


def test_profile_playbook_scan_is_offered_as_a_look_not_ordered():
    text = read_skill("profile_data")
    assert "Run the scan first" not in text
    assert "Before the steps above" not in text
    assert "changes nothing" in text
    assert "scan" in text


def test_profile_playbook_is_not_a_gate_on_every_analysis():
    text = read_skill("profile_data")
    assert "Use this at the start of every analysis" not in text
    assert "Use this for a dataset the run has not profiled" in text
