"""The harness starts no research lane of its own; it reads what lanes recorded (owner decision, 2026-12-22).

Before, it sent one researcher per uncovered dimension of a keyword-matched domain: 5,234 lanes in 1,013 stored missions, 73% of
the lane reports incomplete. The research plan and the lead now decide what to research."""
from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.runtime.goal import _harness_plan

FLAT = {"kind": "tool", "tool": "inspect_data", "args": {}, "result": {"file": "rate.csv", "profile": {"columns": [
    {"kind": "time", "name": "date", "duplicate_timestamps": 0}, {"kind": "number", "name": "rate"}]}}}
TOOLS = {"web_research": object(), "web_search": object(), "driver_map": object(), "sandbox_python": object()}
GOAL = "Forecast the RBA cash rate for 5 years"


def _calls(n):
    return [{"kind": "tool", "tool": "web_search", "args": {"queries": [f"q{k}"]}, "result": {"ok": True, "sources": []}}
            for k in range(n)]


def test_no_researcher_is_started_for_an_uncovered_topic():
    for goal in (GOAL, "Forecast the English Premier League 2026/27 final table"):
        for n in (1, 6, 12, 30):
            plan = _harness_plan(goal, [FLAT] + _calls(n), TOOLS)
            assert plan is None or plan.get("agent_type") != "researcher", (goal, n, plan)


def test_driver_state_reads_the_records_of_the_mission():
    state = pq.driver_state([FLAT] + _calls(3), GOAL)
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
