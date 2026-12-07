"""Mission 19 (owner, 2026-12-07): lanes ended 'Partly done' under closed missions. A lane that stalls or fails gets one
fresh-context successor from a handoff; a mission that ends leaves no partial lane open; a lane's unsupported figure lines are
left out, not the whole report marked partial."""
from __future__ import annotations

import pytest

from prophet_agent.api import activity
from prophet_agent.runtime import grounding, lanes
from prophet_agent.runtime.agent_sessions import AgentSessions, SessionConflict
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store
from tests.prophet_agent.test_lanes import LaneBrain, _fan_out, _tool


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "succ.sqlite")
    yield s
    s.close()


class HandoffBrain(LaneBrain):
    """A successor (its brief carries the handoff) finishes at once; the first-wave lane 'angle 1' breaks."""

    def decide(self, messages, schema, name):
        head = messages[1]["content"].split("Available tools")[0]
        if "HANDOFF from lane" in head:
            with self.lock:
                self.calls += 1
                if name != "eval":
                    self.seen.setdefault("handoff", []).append(messages[1]["content"])
            if name == "eval":
                return {"verdict": "met", "reason": "enough", "answer": "successor report", "findings": ["a finding"]}
            return {"action": "finish", "rationale": "done"}
        return super().decide(messages, schema, name)


def test_a_failed_lane_gets_one_successor_and_is_marked_superseded(store):
    brain = HandoffBrain([_fan_out(3), {"action": "finish", "rationale": "d"}], {}, fail_marker="angle 1")
    mid = store.create_mission("g", {})
    out = Runtime(store).run(mid, goal_program("g", {"web_search": _tool("web_search")}, brain))
    assert out["status"] == "completed"
    ev = out["result"]["evidence"]
    subs = {h["agent_id"]: h for h in ev if h.get("kind") == "subagent"}
    assert set(subs) == {"a1", "a2", "a3", "a4"}
    assert subs["a2"]["status"] == "failed" and subs["a4"]["successor_of"] == "a2" and subs["a4"]["status"] == "met"
    assert subs["a4"]["task"] == "angle 1", "the report shows the lead's brief, not the handoff text"
    assert len(brain.seen["handoff"]) == 1 and "angle 1" in brain.seen["handoff"][0]
    digest = next(h for h in ev if h.get("kind") == "lanes")
    row = {r["lane"]: r for r in digest["lanes"]}
    assert row["a2"].get("superseded_by") == "a4" and row["a4"].get("successor_of") == "a2"
    sessions = AgentSessions(store)
    assert sessions.get(mid, "a2")["status"] == "superseded"
    assert sessions.get(mid, "a4")["status"] == "completed"
    # a replay reads every stored step back: no new model call, same agents
    calls = brain.calls
    again = Runtime(store).run(mid, goal_program("g", {"web_search": _tool("web_search")}, brain))
    assert brain.calls == calls and again["status"] == "completed"


def test_a_lane_that_met_gets_no_successor(store):
    brain = HandoffBrain([_fan_out(2), {"action": "finish", "rationale": "d"}], {})
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", {"web_search": _tool("web_search")}, brain))
    subs = [h for h in out["result"]["evidence"] if h.get("kind") == "subagent"]
    assert len(subs) == 2 and "handoff" not in brain.seen


def test_successor_wanted_reads_stall_and_failure_but_not_budget_or_a_successor():
    stall = {"status": "partial", "reason": "The analysis kept repeating the same step, so this report rests on what was found"}
    assert lanes.successor_wanted(stall)
    assert lanes.successor_wanted({"status": "failed", "reason": "ValueError: boom"})
    assert not lanes.successor_wanted({"status": "failed", "reason": "BudgetExceeded: max_delegated_calls"})
    assert not lanes.successor_wanted({"status": "partial", "reason": "The sub-agent finished short of its brief: x"})
    assert not lanes.successor_wanted({**stall, "successor_of": "a1"})
    assert not lanes.successor_wanted({"status": "met", "reason": ""})
    assert not lanes.successor_wanted(None)


def test_the_handoff_keeps_the_brief_and_names_the_dead_ends():
    hist = [{"kind": "tool", "tool": "web_fetch", "args": {"url": "https://x.gov/t5"}, "error": "HTTP 404"},
            {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://x.gov/t5"}, "repeat_of": 1, "result": {}}]
    obs = {"answer": "PARTIAL REPORT: it read S1 (2026-11-05) RBA statement", "reason": "repeating the same step",
           "evidence": hist}
    task = lanes.handoff_task("Find the RBA table", obs, "a3")
    assert task.startswith("Find the RBA table") and "HANDOFF from lane a3" in task
    assert "https://x.gov/t5" in task and "RBA statement" in task
    assert len(task) <= lanes.SUCCESSOR_HANDOFF + 1_800 + len("Find the RBA table")


def test_a_mission_that_ends_settles_its_partial_lanes(store):
    mid = store.create_mission("g", {})
    sessions = AgentSessions(store)
    sessions.create(mid, "a1", parent_agent_id="main", mode="lane", agent_type="researcher", brief="b", status="running")
    sessions.create(mid, "a2", parent_agent_id="main", mode="lane", agent_type="researcher", brief="b", status="running")
    sessions.create(mid, "a3", parent_agent_id="main", mode="lane", agent_type="researcher", brief="b", status="running")
    sessions.transition(mid, "a1", "partial")
    sessions.transition(mid, "a2", "partial")
    sessions.append(mid, "a2", "superseded", {"by": "a3"}, idem_key="superseded")
    sessions.transition(mid, "a3", "completed")
    store.set_status(mid, "completed")
    assert sessions.get(mid, "a1")["status"] == "completed_with_gaps"
    assert sessions.get(mid, "a2")["status"] == "superseded"
    assert sessions.get(mid, "a3")["status"] == "completed"
    reasons = [e["payload"]["reason"] for e in sessions.transcript(mid, "a1")["items"] if e["kind"] == "status"]
    assert any("mission ended" in r for r in reasons)
    with pytest.raises(SessionConflict):
        sessions.transition(mid, "a1", "partial")


def test_an_interrupted_mission_keeps_its_partial_lanes_resumable(store):
    mid = store.create_mission("g", {})
    sessions = AgentSessions(store)
    sessions.create(mid, "a1", parent_agent_id="main", mode="lane", agent_type="researcher", brief="b", status="running")
    sessions.transition(mid, "a1", "partial")
    store.set_status(mid, "interrupted")
    assert sessions.get(mid, "a1")["status"] == "partial"


def test_a_completed_with_gaps_lane_can_be_resumed_by_its_id(store):
    mid = store.create_mission("g", {})
    sessions = AgentSessions(store)
    sessions.create(mid, "a1", parent_agent_id="main", mode="lane", agent_type="researcher", brief="b", status="running")
    sessions.transition(mid, "a1", "partial")
    store.set_status(mid, "completed")
    assert sessions.resume(mid, "a1", "look again", idem_key="r1")["status"] == "running"


def test_unsupported_figure_lines_are_left_out_and_named():
    text = "## Valuation\n- Forward P/E 17.7x (S1)\n- CAPE 31.2 as of 2026-11\n| Fed | 3.6% |\nPlain sentence."
    out, taken = grounding.strip_unverified(text, ["31.2"])
    assert "CAPE" not in out and "17.7x" in out and "## Valuation" in out and taken == ["31.2"]
    assert grounding.strip_unverified(text, []) == (text, [])
    heading, taken = grounding.strip_unverified("# Report 2026\nbody", ["2026"])
    assert heading.startswith("# Report 2026") and taken == []


def test_the_panel_reads_superseded_and_gaps_after_the_mission_closed():
    reports = {"a1": {"agent_id": "a1", "status": "failed", "answer": ""},
               "a2": {"agent_id": "a2", "status": "partial", "answer": "found X; Y open"},
               "a3": {"agent_id": "a3", "status": "met", "answer": "ok", "successor_of": "a1"}}
    rows = {r["agent_id"]: r["status"] for r in activity._agents([], {}, "completed", reports)}
    assert rows == {"a1": "superseded", "a2": "completed_with_gaps", "a3": "met"}
    running = {r["agent_id"]: r["status"] for r in activity._agents([], {}, "running", reports)}
    assert running["a2"] == "partial" and running["a1"] == "superseded"


class FigureBrain(LaneBrain):
    """A lane whose report states one figure no call printed."""

    def decide(self, messages, schema, name):
        head = messages[1]["content"].split("Available tools")[0]
        if name == "eval" and "research lane" in head:
            with self.lock:
                self.calls += 1
            return {"verdict": "met", "reason": "enough", "findings": ["rate 3.85"],
                    "answer": "- The cash rate is 3.85% (S1)\n- The trimmed mean is 3.27% (S1)\n- Unemployment 4.45% (S1)"}
        return super().decide(messages, schema, name)


def test_a_lane_report_with_one_unprinted_figure_is_met_with_that_line_left_out(store):
    page = {"ok": True, "text": "RBA cash rate 3.85%. Trimmed mean 3.27%."}
    plans = {"angle 0": [{"action": "call_tool", "tool": "web_search", "args": {"q": "rba"}, "rationale": "x"},
                         {"action": "finish", "rationale": "d"}]}
    brain = FigureBrain([_fan_out(1), {"action": "finish", "rationale": "d"}], plans)
    tools = {"web_search": _tool("web_search", lambda args, key: page)}
    out = Runtime(store).run(store.create_mission("g", {}), goal_program("g", tools, brain))
    sub = next(h for h in out["result"]["evidence"] if h.get("kind") == "subagent" and not h.get("successor_of"))
    assert sub["status"] == "met", sub.get("reason")
    assert "4.45" not in sub["answer"] and "3.85%" in sub["answer"] and "3.27%" in sub["answer"]
    assert "left out because no call printed them" in sub["limits"] and "4.45%" in sub["limits"]


def test_a_lead_that_closed_partial_settles_and_can_be_reopened(store):
    """A partial mission's lead ends completed_with_gaps, and a later part reopens it under the same resume rule."""
    mid = store.create_mission("g", {})
    sessions = AgentSessions(store)
    sessions.create(mid, "main", parent_agent_id=None, mode="lead", agent_type="orchestrator", brief="g", status="running")
    sessions.transition(mid, "main", "partial")
    store.set_status(mid, "partial")
    assert sessions.get(mid, "main")["status"] == "completed_with_gaps"
    reopened = sessions.resume(mid, "main", "continue", idem_key="reopen:1")
    assert reopened["status"] == "running"
