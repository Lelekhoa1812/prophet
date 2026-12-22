"""Mission 17: the lead-to-sub-agent brief (done-when, decisions, budget) and the structured report back (A2A states)."""
from prophet_agent.runtime import a2a, agents, goal
from prophet_agent.runtime.goal import GoalConfig

from tests.prophet_agent.test_subagent_durability import ARGS, _run, store  # noqa: F401  (store is a fixture)


def _tool(n_ok=True, err=None):
    h = {"kind": "tool", "tool": "web_research", "args": ARGS}
    if err:
        h["error"] = err
    else:
        h["result"] = {"events": [1]}
    return h


def test_criteria_default_to_the_return_and_are_numbered():
    assert a2a.criteria({}) == [{"id": "C1", "text": a2a.DEFAULT_CRITERION}]
    got = a2a.criteria({"done_when": ["cash rate level with date", "  ", "two bank forecasts"]})
    assert [c["id"] for c in got] == ["C1", "C2"] and got[1]["text"] == "two bank forecasts"


def test_brief_carries_why_criteria_decisions_and_stop_rules():
    spec = {"task": "find the RBA cash rate", "why": "it sets the forecast's base", "done_when": ["level and date from rba.gov.au"]}
    text = goal._brief(spec, agents.TYPES["researcher"], "a1", False, decisions=["- Which horizon? -> 12 months"],
                       budget={"steps": 20, "parts": None, "repeat_run": 2})
    assert "Why it matters: it sets the forecast's base" in text
    assert "C1. level and date from rba.gov.au" in text
    assert "- Which horizon? -> 12 months" in text and "do not reopen" in text
    assert "20 steps per part, more parts follow while each part finds new results" in text
    assert "2 such repeats" in text


def test_a_mark_stands_only_on_the_agents_own_cited_steps():
    spec = {"done_when": ["level", "forecasts", "minutes"]}
    seeded = {**_tool(), "seeded": True}
    history = [seeded, _tool(), _tool(err="403 Forbidden"), _tool()]
    marks = [{"id": "c1", "status": "met", "evidence": "step 2"},
             {"id": "C2", "status": "unavailable", "evidence": "steps 3"},
             {"id": "C3", "status": "met", "evidence": "step 1"}]          # step 1 is the lead's seeded result, not its own
    checked = a2a.check_criteria(spec, marks, history)
    assert [c["status"] for c in checked] == ["met", "unavailable", "open"]
    assert checked[2]["claimed"] == "met"
    assert a2a.outcome(checked) == "incomplete"
    assert a2a.outcome(checked[:2]) == "completed_with_limits" and a2a.outcome(checked[:1]) == "completed"
    assert a2a.check_criteria(spec, [{"id": "C1", "status": "met", "evidence": "steps 2-4"}], history)[0]["status"] == "met"


def test_report_maps_prophet_status_to_a2a_states():
    checked = [{"id": "C1", "text": "x", "status": "met", "evidence": "step 2"}]
    assert a2a.report("met", "a1", checked, [], {})["state"] == "TASK_STATE_COMPLETED"
    assert a2a.report("partial", "a1", checked, [], {})["outcome"] == "completed"
    assert a2a.report("not_met", "a1", checked, [], {})["state"] == "TASK_STATE_FAILED"
    assert a2a.report("checkpoint", "a1", checked, [], {})["state"] == "TASK_STATE_WORKING"
    assert a2a.report("cancelled", "a1", checked, [], {})["outcome"] == "failed"


def test_a_lane_whose_criteria_marks_show_everything_tried_is_accepted_at_the_first_refusal(store):
    # The refusal names no step, but the evaluator's own marks show C1 met on the lane's call: nothing is left to try.
    call = {"action": "call_tool", "tool": "web_research", "args": ARGS, "rationale": "search"}
    short = {"verdict": "not_met", "answer": "S1 states the decision.", "reason": "the minutes could not be read",
             "findings": ["decision read"], "criteria": [{"id": "C1", "status": "met", "evidence": "step 1"}]}
    obs, brain = _run(store, [call, {"action": "finish", "rationale": "done"}], [short],
                      done_when=("the decision with its date",))
    assert obs["status"] == "met", obs.get("reason")


def test_mission17_a_playbook_folded_by_compaction_is_restated():
    from prophet_agent.runtime.goal import Memo, _folded_playbooks
    read = {"kind": "tool", "tool": "analyst_skill", "args": {"name": "choose-model-by-backtest"}, "result": {"name": "choose_model"}}
    memo = Memo()
    assert _folded_playbooks([read], memo) == ""                # still in view: nothing restated
    memo.covered = 1
    text = _folded_playbooks([read], memo)
    assert text.startswith("Playbook choose_model (restated after compaction):") and len(text) < 3200


def test_mission17_tool_listing_is_bounded_and_unknown_names_get_suggestions():
    import pytest
    from prophet_agent.runtime import capabilities
    from prophet_agent.runtime.runner import Tool
    tools = {f"tool_{k}_x": Tool(f"tool_{k}_x", lambda a, key: {}, idempotent=True,
                                 doc=f"Does thing number {k} with a long description that keeps going. {'More text. ' * 12}") for k in range(200)}
    tools["load_tools"] = capabilities.load_tools_tool(tools)
    text = capabilities.tool_lines(tools, [])
    assert len(text) < 6000 and "names only below" in text and "Does thing number 7" not in text
    with pytest.raises(ValueError, match="did you mean tool_1_x"):
        tools["load_tools"].fn({"names": ["tool_1_y"]}, "k")
    from prophet_agent.catalogue import one_line
    assert one_line("First sentence here. Second one.") == "First sentence here."
    assert one_line("x " * 100).endswith("...") and len(one_line("x " * 100)) <= 123


def test_mission17_a_type_with_none_of_its_tools_is_refused_before_it_runs(store):
    from prophet_agent.runtime.goal import _one_agent
    from prophet_agent.runtime.runner import Runtime, Tool
    from tests.prophet_agent.test_subagent_durability import Queue
    seen = {}

    def program(ctx):
        seen["obs"] = _one_agent(ctx, Queue([], []), {"agent_type": "verifier", "task": "check the table"}, 1,
                                 {"web_research": Tool("web_research", lambda a, k: {}, idempotent=True)}, GoalConfig(), "", [])
        return {"status": "done"}

    Runtime(store, owner="p1").run(store.create_mission("g", {}), program)
    assert seen["obs"]["kind"] == "delegate" and "has none of its tools" in seen["obs"]["error"]


def test_mission17_the_lead_session_closes_with_the_mission(store):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.runtime.goal import goal_program
    from prophet_agent.runtime.runner import Runtime, Tool
    from tests.prophet_agent.test_subagents import KeyedBrain
    brain = KeyedBrain([{"action": "finish", "rationale": "done"}])
    mid = store.create_mission("say hello", {})
    out = Runtime(store).run(mid, goal_program("say hello", {"echo": Tool("echo", lambda a, k: {}, idempotent=True)}, brain))
    assert out["status"] == "completed"
    assert AgentSessions(store).get(mid, "main")["status"] == "completed"


def test_mission17_read_observation_pages_a_sub_agent_report():
    from prophet_agent.runtime.goal import _observation_tool
    report = {"kind": "subagent", "agent_id": "a3", "status": "met", "answer": "A" * 9000, "evidence": [{"secret": "working"}],
              "report": {"state": "TASK_STATE_COMPLETED"}}
    tool = _observation_tool([report])
    first = tool.fn({"step": 1}, "k")
    assert first["pages"] >= 2 and '"agent_id":"a3"' in first["text"].replace(" ", "")
    assert "working" not in "".join(tool.fn({"step": 1, "page": p}, "k")["text"] for p in range(1, first["pages"] + 1))
