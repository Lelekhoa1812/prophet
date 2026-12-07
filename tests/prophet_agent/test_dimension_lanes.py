"""Mission 19 (SPX 1648cba0, 2026-12-07): the fiscal dimension was never researched, the fundamentals check named it only at the
finish, and the mission ended partial. The harness now sends one researcher per uncovered dimension after the lead's first calls."""
from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.runtime.goal import DIMENSION_AFTER_CALLS, _harness_plan

FLAT = {"kind": "tool", "tool": "inspect_data", "args": {}, "result": {"file": "rate.csv", "profile": {"columns": [
    {"kind": "time", "name": "date", "duplicate_timestamps": 0}, {"kind": "number", "name": "rate"}]}}}
WITH_DRIVER_MAP = {"web_research": object(), "web_search": object(), "driver_map": object(), "sandbox_python": object()}
WITHOUT = {"web_research": object(), "sandbox_python": object()}
GOAL = "Forecast the RBA cash rate for 5 years"


def _calls(n):
    return [{"kind": "tool", "tool": "web_search", "args": {"queries": [f"q{k}"]}, "result": {"ok": True, "sources": []}}
            for k in range(n)]


def test_nothing_is_sent_before_the_lead_has_made_its_first_calls():
    # FLAT is itself a successful call, so DIMENSION_AFTER_CALLS - 2 more calls is one short of the threshold
    assert _harness_plan(GOAL, [FLAT] + _calls(DIMENSION_AFTER_CALLS - 2), WITH_DRIVER_MAP) is None


def test_an_uncovered_dimension_gets_one_researcher_that_can_record_its_findings():
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    plan = _harness_plan(GOAL, history, WITH_DRIVER_MAP)
    assert plan is not None and plan["action"] == "delegate"
    assert plan["auto"].startswith("dimension:") and plan["agent_type"] == "researcher"
    assert "driver_map" in plan["tools"] and "web_search" in plan["tools"] and "sandbox_python" not in plan["tools"]
    assert "action record" in plan["task"] and "evidence" in plan["task"]
    assert "the " in plan["task"] and "dimension only" in plan["task"]


def test_a_dimension_is_sent_once_and_then_the_next_gap_is_sent():
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    first = _harness_plan(GOAL, history, WITH_DRIVER_MAP)
    done = history + [{"kind": "subagent", "agent_type": "researcher", "auto": first["auto"]}]
    second = _harness_plan(GOAL, done, WITH_DRIVER_MAP)
    assert second is not None and second["auto"] != first["auto"] and second["auto"].startswith("dimension:")
    all_done = done + [{"kind": "subagent", "agent_type": "researcher", "auto": second["auto"]}]
    third = _harness_plan(GOAL, all_done, WITH_DRIVER_MAP)
    assert third is None or third.get("auto") not in (first["auto"], second["auto"])


def test_the_same_history_gives_the_same_researcher():
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    assert _harness_plan(GOAL, history, WITH_DRIVER_MAP) == _harness_plan(GOAL, history, WITH_DRIVER_MAP)


def test_a_mission_without_driver_map_or_web_tools_is_not_sent_one():
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    plan = _harness_plan(GOAL, history, WITHOUT)
    assert plan is None or not plan.get("auto", "").startswith("dimension:")


def test_a_sports_table_sends_a_lane_for_each_uncovered_family():
    """Live (EPL b0949248, round 20261207-193654): the fundamentals check named four sports families as uncovered, and the
    harness sent no lane for any of them because a sports table had no dimension gaps. Each family is now its own gap."""
    goal = "Forecast the English Premier League 2026/27 final table"
    gaps = dfam.dimension_gaps("sports_league", [])
    assert gaps and all(fams == [dim] for dim, fams in gaps)
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    first = _harness_plan(goal, history, WITH_DRIVER_MAP)
    assert first is not None and first["auto"].startswith("dimension:") and first["agent_type"] == "researcher"
    assert first["auto"].split(":", 1)[1] in {dim for dim, _ in gaps}
    done = history + [{"kind": "subagent", "agent_type": "researcher", "auto": first["auto"]}]
    second = _harness_plan(goal, done, WITH_DRIVER_MAP)
    assert second is not None and second["auto"] != first["auto"]
    # Covered families leave the gap list: a researched family is not sent again.
    assert all(dim != first["auto"].split(":", 1)[1] for dim, _ in dfam.dimension_gaps("sports_league", [first["auto"].split(":", 1)[1]]))


def test_the_gap_names_families_with_their_place_queries():
    fams = dfam.gap_families(GOAL, "policy_rate", "political")
    assert fams and all(dfam.DIMENSION.get(f["family"]) == "political" for f in fams)
    assert all("{place}" not in q for f in fams for q in f["queries"])


def test_driver_state_is_shared_with_the_check():
    history = [FLAT] + _calls(3)
    state = pq.driver_state(history, GOAL)
    assert set(state) >= {"researched", "tested", "good", "findings", "domain"} and state["domain"] == "policy_rate"


def test_a_lane_that_records_its_own_family_counts_as_researched():
    """The researcher's own driver_map record and the page it read are in the lane's history; the mission counts the family."""
    url = "https://www.budget.gov.au/2026-27/budget-paper-1.htm"
    page = {"kind": "tool", "tool": "web_fetch", "args": {"url": url}, "result": {"ok": True, "text": "Budget balance: deficit of "
            "$34.3 billion in 2026-27 (budget paper 1, dated 2026-05-12)", "sources": [{"id": "S1", "url": url, "date": "2026-05-12"}]}}
    record = {"kind": "tool", "tool": "driver_map", "args": {"action": "record", "domain": "policy_rate", "target": GOAL,
              "findings": [{"family": "fiscal_policy", "signal": "budget balance 2026-27", "kind": "researched",
                            "direction": "up", "effect": "deficit of $34.3 billion adds to demand", "evidence": url}]},
              "result": {"ok": True, "run_id": "d" * 32}}
    lane = {"kind": "subagent", "agent_type": "researcher", "auto": "dimension:political", "evidence": [page, record]}
    state = pq.driver_state([FLAT, lane], GOAL)
    assert "fiscal_policy" in state["researched"]
    assert dfam.dimension_of("fiscal_policy") == "political"
    gaps = [dim for dim, _ in dfam.dimension_gaps("policy_rate", state["researched"])]
    assert "political" not in gaps


def test_a_dimension_lane_that_recorded_nothing_gets_one_retry_with_the_record_instruction():
    """Live (SPX 89d0cf62, round 20261207-193654): the political, geopolitical, industrial and social lanes finished with no
    driver_map record, and no lane was sent again. One retry per dimension now, and the retry says what to record."""
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    first = _harness_plan(GOAL, history, WITH_DRIVER_MAP)
    done = history + [{"kind": "subagent", "agent_type": "researcher", "auto": first["auto"], "evidence": _calls(2)}]
    again = _harness_plan(GOAL, done, WITH_DRIVER_MAP)
    dim = first["auto"].split(":", 1)[1]
    assert again is not None and again["auto"] == first["auto"] + "#retry"
    assert "without recording any finding" in again["task"] and "action record" in again["task"]
    # the retry is sent once: its own lane, recorded or not, is not sent again
    retried = done + [{"kind": "subagent", "agent_type": "researcher", "auto": again["auto"], "evidence": _calls(2)}]
    later = _harness_plan(GOAL, retried, WITH_DRIVER_MAP)
    assert later is None or later.get("auto") not in (first["auto"], again["auto"]), dim


def test_a_dimension_lane_that_recorded_its_findings_is_not_retried():
    record = {"kind": "tool", "tool": "driver_map", "args": {"action": "record", "findings": []},
              "result": {"ok": True, "run_id": "e" * 32}}
    history = [FLAT] + _calls(DIMENSION_AFTER_CALLS)
    first = _harness_plan(GOAL, history, WITH_DRIVER_MAP)
    done = history + [{"kind": "subagent", "agent_type": "researcher", "auto": first["auto"], "evidence": [record]}]
    nxt = _harness_plan(GOAL, done, WITH_DRIVER_MAP)
    assert nxt is None or nxt.get("auto") != first["auto"] + "#retry"
