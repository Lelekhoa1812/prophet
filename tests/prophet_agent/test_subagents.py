"""Sub-agents: typed, briefed, scoped, with their own notes, parallel when asked, resumable, replay-stable."""
from __future__ import annotations

import threading

import pytest

from prophet_agent.runtime import agents
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store


class KeyedBrain:
    """Decides by the goal text a loop works on, so threads cannot swap each other's script. Counts calls."""

    def __init__(self, parent_plans, sub_plans=None):
        self.parent = list(parent_plans)
        self.sub = dict(sub_plans or {})        # marker in the brief -> list of plans
        self.lock = threading.Lock()
        self.calls = 0
        self.briefs: list[str] = []

    def _goal(self, messages):
        return messages[1]["content"].split("Goal:\n", 1)[1].split("\n\n", 1)[0] if len(messages) > 1 else ""

    def decide(self, messages, schema, name):
        with self.lock:
            self.calls += 1
            goal = messages[1]["content"]
            if name == "eval":
                return {"verdict": "met", "reason": "enough", "answer": "report " + ("sub" if "sub-agent a" in goal.split("Available tools")[0] else "final")}
            for marker, plans in self.sub.items():
                if marker in goal.split("Available tools")[0]:
                    self.briefs.append(goal)
                    return plans.pop(0) if plans else {"action": "finish", "rationale": "done"}
            return self.parent.pop(0) if self.parent else {"action": "finish", "rationale": "done"}


def _tool(name, fn=None):
    return Tool(name, fn or (lambda args, key: {"ok": True, "echo": args}), idempotent=True)


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "sub.sqlite")
    yield s
    s.close()


def _run(store, program):
    mid = store.create_mission("g", {})
    return mid, Runtime(store).run(mid, program)


def test_agent_types_scope_the_tools_and_never_widen_them():
    available = {n: _tool(n) for n in ("sandbox_python", "web_search", "notes", "timesfm_forecast", "ask_owner")}
    researcher = agents.allowed(agents.TYPES["researcher"], available)
    assert set(researcher) == {"web_search", "sandbox_python", "notes"}, "only the tools the mission has, and only the type's own"
    assert set(agents.allowed(agents.TYPES["general"], available)) == set(available)
    assert agents.get("nope") is None and agents.get(None).name == "general"
    assert "researcher" in agents.describe()


def test_the_brief_reaches_the_sub_agent_and_its_tools_are_scoped(store):
    brain = KeyedBrain(
        [{"action": "delegate", "task": "find the policy rate path", "agent_type": "researcher",
          "deliverable": "three dated findings", "constraints": "central banks only", "rationale": "r"}, {"action": "finish", "rationale": "d"}],
        {"sub-agent a1": [{"action": "finish", "rationale": "nothing to search"}]})
    tools = {"web_search": _tool("web_search"), "timesfm_forecast": _tool("timesfm_forecast")}
    _, out = _run(store, goal_program("g", tools, brain))
    sub = out["result"]["evidence"][0]
    assert sub["agent_id"] == "a1" and sub["agent_type"] == "researcher"
    assert "web_search" in sub["tools"] and "notes" in sub["tools"] and "timesfm_forecast" not in sub["tools"]
    brief = brain.briefs[0]
    assert "three dated findings" in brief and "central banks only" in brief and "find the policy rate path" in brief


def test_notes_are_each_agents_own_memory_and_readable_by_the_parent(store):
    brain = KeyedBrain(
        [{"action": "delegate", "task": "dig", "agent_type": "analyst", "rationale": "r"},
         {"action": "call_tool", "tool": "notes", "args": {"action": "read", "scope": "a1", "name": "found"}, "rationale": "read"},
         {"action": "finish", "rationale": "d"}],
        {"sub-agent a1": [{"action": "call_tool", "tool": "notes", "args": {"action": "write", "name": "found", "text": "run abc: trend up"}, "rationale": "keep"},
                          {"action": "finish", "rationale": "d"}]})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    read = [h for h in out["result"]["evidence"] if h.get("tool") == "notes"][0]
    assert read["result"]["text"] == "run abc: trend up"
    assert store.note_list(store.missions()[0]["id"] if hasattr(store, "missions") else _mid(store), "a1")[0]["name"] == "found"


def _mid(store):
    return store.conn.execute("SELECT id FROM missions").fetchone()["id"]


def test_a_sub_agent_cannot_write_into_another_scope(store):
    from prophet_agent.tools.notes_tool import notes_tool
    mid = store.create_mission("g", {})
    tool = notes_tool(store, mid, "a2")
    with pytest.raises(ValueError, match="your own scope"):
        tool.fn({"action": "write", "name": "x", "text": "t", "scope": "main"}, "k")
    assert tool.fn({"action": "append", "name": "x", "text": "one"}, "k")["saved"]
    assert tool.fn({"action": "append", "name": "x", "text": "two"}, "k")["chars"] == len("one\ntwo")
    with pytest.raises(ValueError, match="unknown arguments"):
        tool.fn({"action": "list", "bogus": 1}, "k")


def test_parallel_sub_agents_run_together_and_replay_without_new_model_calls(store):
    plans = [{"action": "delegate", "rationale": "r", "tasks": [
        {"task": "slice alpha", "agent_type": "analyst"}, {"task": "slice beta", "agent_type": "analyst"},
        {"task": "slice gamma", "agent_type": "researcher"}]},
        {"action": "finish", "rationale": "d"}]
    sub = {f"slice {n}": [{"action": "call_tool", "tool": "sandbox_python", "args": {"code": n}, "rationale": "x"},
                          {"action": "finish", "rationale": "d"}] for n in ("alpha", "beta")}
    brain = KeyedBrain(plans, sub)
    tools = {"sandbox_python": _tool("sandbox_python", lambda a, k: {"ok": True, "stdout": f"did {a['code']}"}),
             "web_search": _tool("web_search")}
    mid = store.create_mission("g", {})
    out = Runtime(store).run(mid, goal_program("g", tools, brain))
    assert out["status"] == "completed"
    subs = [h for h in out["result"]["evidence"] if h.get("kind") == "subagent"]
    assert [s["agent_id"] for s in subs] == ["a1", "a2", "a3"] and {s["agent_type"] for s in subs} == {"analyst", "researcher"}
    assert any("did alpha" in str(s["evidence"]) for s in subs) and any("did beta" in str(s["evidence"]) for s in subs)
    calls = brain.calls
    again = Runtime(store).run(store.create_mission("g", {}), goal_program("g", tools, KeyedBrain(plans, {})))   # fresh mission: runs
    assert again["status"] == "completed"
    # Replay: the same mission against the stored ledger asks the model for nothing new.
    store.set_status(mid, "running")
    replay_brain = KeyedBrain([], {})
    Runtime(store).run(mid, goal_program("g", tools, replay_brain))
    assert replay_brain.calls == 0 and calls > 0


def test_resume_continues_an_earlier_sub_agent_with_its_history(store):
    brain = KeyedBrain(
        [{"action": "delegate", "task": "first look", "agent_type": "analyst", "rationale": "r"},
         {"action": "delegate", "task": "now check the second column", "agent_type": "analyst", "resume": "a1", "rationale": "r"},
         {"action": "finish", "rationale": "d"}],
        {"first look": [{"action": "call_tool", "tool": "sandbox_python", "args": {"code": "one"}, "rationale": "x"}, {"action": "finish", "rationale": "d"}],
         "second column": [{"action": "finish", "rationale": "d"}]})
    tools = {"sandbox_python": _tool("sandbox_python", lambda a, k: {"ok": True, "stdout": "FIRST-RUN-OUTPUT"})}
    _, out = _run(store, goal_program("g", tools, brain))
    subs = [h for h in out["result"]["evidence"] if h.get("kind") == "subagent"]
    # Mission 17: a resume continues the same agent under its own id, session and transcript.
    assert len(subs) == 2 and subs[1]["agent_id"] == "a1"
    assert any("FIRST-RUN-OUTPUT" in str(h) for h in subs[1]["evidence"]), "the resumed agent keeps what it had done"
    assert any("continuing earlier work" in b for b in brain.briefs)
    from prophet_agent.runtime.agent_sessions import AgentSessions
    sessions = AgentSessions(store)
    mid = store.conn.execute("SELECT id FROM missions ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    roster = [r["agent_id"] for r in sessions.list(mid, parent_agent_id="main")["items"]]
    events = [e["kind"] for e in sessions.transcript(mid, "a1", limit=1000)["items"]]
    assert roster == ["a1"] and "resumed" in events and sessions.get(mid, "a1")["status"] == "completed"


def test_ids_never_issued_are_new_work_and_a_wrong_label_is_still_refused():
    from prophet_agent.runtime.goal import new_work_ids
    plan = {"action": "delegate", "rationale": "r", "tasks": [{"task": "timeline", "resume": "a1"}, {"task": "platforms", "resume": "a2"}]}
    assert [t.get("resume") for t in new_work_ids(plan, [])["tasks"]] == [None, None], "nothing exists to resume"
    ran = [{"kind": "subagent", "agent_id": "a1"}]
    assert [t.get("resume") for t in new_work_ids(plan, ran)["tasks"]] == ["a1", None]
    assert new_work_ids({"action": "delegate", "task": "t", "resume": "the tariff one"}, ran)["resume"] == "the tariff one"
    assert new_work_ids({"action": "delegate", "task": "t", "resume": "t2.a1"}, [])["resume"] == "t2.a1", "an earlier turn's agent"


def test_work_runs_whichever_field_the_lead_wrote_it_in():
    """Comparison run, 2026-12-22: 21 of 31 delegations put the work in ``lanes`` beside or instead of ``tasks``; it was refused or
    dropped without a word."""
    from prophet_agent.runtime.goal import one_handover
    base = {"action": "delegate", "rationale": "r"}
    lane = [{"task": f"player {k}", "name": f"p{k}"} for k in range(5)]
    spread = one_handover({**base, "lanes": lane}, [])
    assert spread["action"] == "lanes" and spread["lanes"] == lane
    twice = one_handover({**base, "task": "Get prices", "tasks": [{"task": "Get prices"}], "lanes": [{"task": "get  prices"}]}, [])
    assert twice["action"] == "delegate" and [t["task"] for t in twice["tasks"]] == ["Get prices"] and "lanes" not in twice
    both = one_handover({**base, "tasks": [{"task": "polls", "agent_type": "analyst"}], "lanes": [{"task": "seats"}]}, [])
    assert [(t["task"], t["agent_type"]) for t in both["tasks"]] == [("polls", "analyst"), ("seats", "researcher")]
    many = one_handover({**base, "tasks": [{"task": "polls", "resume": "a1"}], "lanes": lane}, [])
    assert many["action"] == "lanes" and len(many["lanes"]) == 6 and "resume" not in many["lanes"][0]
    heading = one_handover({**base, "task": "profile everyone", "lanes": lane}, [])
    assert heading["action"] == "lanes" and heading["lanes"] == lane and "task" not in heading
    alone = {"action": "lanes", "rationale": "r", "lanes": lane}
    assert one_handover(alone, [])["lanes"] == lane
    assert one_handover({**base, "task": "one"}, []) == {**base, "task": "one"}
    assert one_handover({"action": "finish", "rationale": "r"}, []) == {"action": "finish", "rationale": "r"}


def test_resuming_an_agent_without_a_task_continues_its_brief():
    from prophet_agent.runtime.goal import one_handover
    ran = [{"kind": "subagent", "agent_id": "a1", "task": "read the budget"}]
    plan = {"action": "delegate", "rationale": "r", "resume": "a1"}
    assert one_handover(plan, ran)["task"] == "read the budget" and one_handover(plan, ran)["resume"] == "a1"
    assert one_handover(plan, []) == plan, "nothing to continue: the refusal explains it"


def test_research_sent_beside_a_tool_call_starts_on_the_next_step(store):
    """Housing, 2026-12-22: three steps in a row called a tool and listed researchers; the researchers were dropped."""
    done = [{"action": "finish", "rationale": "d"}]
    brain = KeyedBrain([{"action": "call_tool", "tool": "sandbox_python", "args": {"code": "1"}, "rationale": "r",
                         "tasks": [{"task": "the rates"}, {"task": "the prices"}]}, *done], {"the rates": done, "the prices": done})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    kinds = [h["kind"] for h in out["result"]["evidence"] if h.get("kind") in ("tool", "subagent")]
    assert out["status"] == "completed" and kinds == ["tool", "subagent", "subagent"]


def test_one_task_beside_a_tool_call_only_describes_it():
    from prophet_agent.runtime.goal import also_handed_out
    call = {"action": "call_tool", "tool": "t", "args": {}, "rationale": "r"}
    assert also_handed_out({**call, "tasks": [{"task": "a"}]}) is None and also_handed_out({**call, "task": "a"}) is None
    assert also_handed_out({**call, "lanes": [{"task": "a"}, {"task": "b"}]})["action"] == "lanes"
    assert also_handed_out({"action": "delegate", "tasks": [{"task": "a"}, {"task": "b"}], "rationale": "r"}) is None
    pages = [{"name": "read it", "task": f"read_observation step 17 page {n}"} for n in (1, 2, 3)]
    assert also_handed_out({"action": "call_tool", "tool": "read_observation", "args": {}, "rationale": "r", "lanes": pages}) is None


def test_tools_named_in_a_brief_are_added_to_the_agents_own(store):
    """A lead that named one tool left the researcher without search (seven missions, 2026-12-22)."""
    done = [{"action": "finish", "rationale": "d"}]
    brain = KeyedBrain([{"action": "delegate", "rationale": "r", "task": "find it", "agent_type": "researcher",
                         "tools": ["timesfm_forecast"]}, *done], {"find it": done})
    tools = {n: _tool(n) for n in ("web_search", "timesfm_forecast", "sandbox_python", "driver_scan")}
    _, out = _run(store, goal_program("g", tools, brain))
    sub = next(h for h in out["result"]["evidence"] if h.get("kind") == "subagent")
    assert {"web_search", "sandbox_python", "timesfm_forecast"} <= set(sub["tools"]) and "driver_scan" not in sub["tools"]


def test_lanes_sent_as_a_delegate_are_run(store):
    done = [{"action": "finish", "rationale": "d"}]
    brain = KeyedBrain([{"action": "delegate", "rationale": "r", "lanes": [{"task": "the rates"}, {"task": "the prices"}]}, *done],
                       {"the rates": done, "the prices": done})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    assert [h["agent_id"] for h in out["result"]["evidence"] if h.get("kind") == "subagent"] == ["a1", "a2"]


def test_the_first_researchers_run_when_the_lead_numbers_them_in_resume(store):
    brain = KeyedBrain([{"action": "delegate", "rationale": "r", "tasks": [{"task": "first column", "resume": "a1"},
                                                                          {"task": "second column", "resume": "a2"}]},
                        {"action": "finish", "rationale": "d"}],
                       {"first column": [{"action": "finish", "rationale": "d"}], "second column": [{"action": "finish", "rationale": "d"}]})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    assert [h["agent_id"] for h in out["result"]["evidence"] if h.get("kind") == "subagent"] == ["a1", "a2"]


def test_one_agent_is_not_given_two_tasks_at_once(store):
    """Mission HOUSING (2026-12-22): three parallel tasks all resumed a1, wrote one transcript and failed the mission."""
    done = [{"action": "finish", "rationale": "d"}]
    brain = KeyedBrain([{"action": "delegate", "rationale": "r", "task": "first look"},
                        {"action": "delegate", "rationale": "r", "tasks": [{"task": "the rates", "resume": "a1"},
                                                                          {"task": "the prices", "resume": "a1"},
                                                                          {"task": "the migration", "resume": "a1"}]}, *done],
                       {"first look": done, "the rates": done, "the prices": done, "the migration": done})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    ran = [h["agent_id"] for h in out["result"]["evidence"] if h.get("kind") == "subagent"]
    assert out["status"] == "completed" and ran.count("a1") == 2 and len(set(ran)) == 3


def test_unknown_type_resume_and_limit_are_refused_with_the_fix(store):
    brain = KeyedBrain([{"action": "delegate", "task": "first column", "rationale": "r"},
                        {"action": "delegate", "task": "t", "agent_type": "general", "resume": "the tariff one", "rationale": "r"},
                        {"action": "finish", "rationale": "d"}], {"first column": [{"action": "finish", "rationale": "d"}]})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    err = next(h["error"] for h in out["result"]["evidence"] if h.get("kind") == "delegate" and h.get("error"))
    assert "no earlier sub-agent 'the tariff one'" in err
    assert "exact existing agent ID" in err
    assert "omit resume or set it to an empty string" in err
    assert "readable label in name" in err


def test_labels_in_resume_start_new_children_when_no_sub_agent_exists(store):
    tasks = [
        {"task": "Canary alpha: invoke probe_echo with label alpha", "name": "alpha", "agent_type": "general",
         "tools": ["probe_echo"], "resume": "alpha"},
        {"task": "Canary beta: invoke probe_echo with label beta", "name": "beta", "agent_type": "general",
         "tools": ["probe_echo"], "resume": "beta"},
    ]
    brain = KeyedBrain(
        [{"action": "delegate", "tasks": tasks, "rationale": "new independent tasks"},
         {"action": "finish", "rationale": "both receipts are recorded"}],
        {"Canary alpha": [{"action": "call_tool", "tool": "probe_echo", "args": {"task": "alpha"}, "rationale": "verify alpha"},
                           {"action": "finish", "rationale": "alpha receipt recorded"}],
         "Canary beta": [{"action": "call_tool", "tool": "probe_echo", "args": {"task": "beta"}, "rationale": "verify beta"},
                          {"action": "finish", "rationale": "beta receipt recorded"}]})
    receipts = []
    def echo(args, _key):
        receipt = {"receipt": "probe_echo_verified", "task": args["task"]}
        receipts.append(receipt)
        return receipt

    mid, out = _run(store, goal_program("g", {"probe_echo": _tool("probe_echo", echo)}, brain))
    delegate_errors = [h["error"] for h in out["result"]["evidence"] if h.get("kind") == "delegate" and h.get("error")]
    subs = [h for h in out["result"]["evidence"] if h.get("kind") == "subagent"]
    assert not delegate_errors
    assert {sub["name"].casefold() for sub in subs} == {"alpha", "beta"}
    assert {row["task"] for row in receipts} == {"alpha", "beta"}
    from prophet_agent.runtime.agent_sessions import AgentSessions
    sessions = AgentSessions(store)
    for sub in subs:
        transcript = sessions.transcript(mid, sub["agent_id"], limit=100)
        assert any(item.get("kind") == "step" for item in transcript["items"])


def test_a_report_figure_no_tool_printed_is_flagged_to_the_lead_agent(store):
    class Brain(KeyedBrain):
        def decide(self, messages, schema, name):
            if name == "eval" and "sub-agent a1" in messages[1]["content"].split("Available tools")[0]:
                return {"verdict": "met", "reason": "ok", "answer": "The rate will reach 7.77 percent."}
            return super().decide(messages, schema, name)
    brain = Brain([{"action": "delegate", "task": "rates", "agent_type": "analyst", "rationale": "r"}, {"action": "finish", "rationale": "d"}],
                  {"rates": [{"action": "finish", "rationale": "d"}]})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain))
    assert any(f.startswith("7.77") for f in out["result"]["evidence"][0]["unverified"])    # "7.77 percent": the unit stays on the token


def test_a_research_delegation_the_lead_makes_is_replayed_without_asking_the_model(store):
    # Owner decision, 2026-12-22: the harness starts no researcher; the lead delegates one itself. The stored delegation and
    # its calls must still replay with no model call on resume.
    inspect = {"file": "wti.csv", "profile": {"columns": [{"kind": "time", "name": "date", "duplicate_timestamps": 0},
                                                          {"kind": "number", "name": "price"}]}}
    tools = {"inspect_data": _tool("inspect_data", lambda a, k: inspect), "web_research": _tool("web_research")}
    goal = "Forecast the WTI spot price for 20 trading days"
    brain = KeyedBrain([{"action": "call_tool", "tool": "inspect_data", "args": {"file": "wti.csv"}, "rationale": "look"},
                        {"action": "delegate", "task": "OPEC and EIA context for the WTI series", "agent_type": "researcher",
                         "rationale": "outside context the history cannot show"},
                        {"action": "finish", "rationale": "done"}],
                       {"OPEC and EIA context": [{"action": "call_tool", "tool": "web_research", "args": {"queries": ["opec"]},
                                                  "rationale": "r"}, {"action": "finish", "rationale": "done"}]})
    mid, out = _run(store, goal_program(goal, tools, brain))
    subs = [h for h in out["result"]["evidence"] if h.get("kind") == "subagent"]
    assert len(subs) == 1 and subs[0]["agent_type"] == "researcher" and not subs[0].get("auto"), "only the lead's delegation"
    assert any("OPEC and EIA context" in b for b in brain.briefs)
    calls = brain.calls
    replay = KeyedBrain([], {})
    store.set_status(mid, "running")
    out2 = Runtime(store).run(mid, goal_program(goal, tools, replay))
    assert replay.calls == 0 and out2["status"] == out["status"], "the stored steps replay; nothing is asked again"
    assert calls > 0


def test_sub_agents_do_not_spend_the_lead_agents_allowance(store):
    inspect = {"file": "wti.csv", "profile": {"columns": [{"kind": "time", "name": "date", "duplicate_timestamps": 0},
                                                          {"kind": "number", "name": "price"}]}}
    tools = {"inspect_data": _tool("inspect_data", lambda a, k: inspect), "web_research": _tool("web_research"),
             "backtest_series": _tool("backtest_series")}
    goal = "Forecast the WTI spot price for 20 trading days"
    brain = KeyedBrain([{"action": "call_tool", "tool": "inspect_data", "args": {"file": "wti.csv"}, "rationale": "look"},
                        {"action": "delegate", "task": "OPEC, EIA and Fed context", "agent_type": "researcher", "rationale": "r"},
                        {"action": "call_tool", "tool": "backtest_series", "args": {"horizon": 20}, "rationale": "score"},
                        {"action": "finish", "rationale": "done"}],
                       {"OPEC, EIA and Fed context": [{"action": "call_tool", "tool": "web_research", "args": {"queries": [q]},
                                                       "rationale": "r"} for q in ("opec", "eia", "fed")]
                                                      + [{"action": "finish", "rationale": "done"}]})
    mid = store.create_mission(goal, {"max_tool_calls": 2})
    out = Runtime(store).run(mid, goal_program(goal, tools, brain))
    tools_used = [h.get("tool") for h in out["result"]["evidence"] if h.get("kind") == "tool"]
    assert "backtest_series" in tools_used, out        # the lead's second call still fits its own allowance of 2
    assert store.count_tool_calls(mid) == 5            # 2 by the lead, 3 by the delegated researcher


def test_the_first_stall_leaves_the_next_step_to_the_planner_before_stopping(store):
    same = {"action": "call_tool", "tool": "sandbox_python", "args": {"code": "print(1)"}, "rationale": "again"}
    cell = _tool("sandbox_python", lambda a, k: {"ok": True, "run_id": "a" * 32, "stdout": "1", "outputs": []})
    tools = {"sandbox_python": cell, "inspect_data": _tool("inspect_data")}
    brain = KeyedBrain([same] * 30, {})
    goal = "Forecast daily sales for the next 14 days"
    mid = store.create_mission(goal, {})
    out = Runtime(store).run(mid, goal_program(goal, tools, brain, GoalConfig(max_iterations=30, stall_window=4)))
    ev = out["result"]["evidence"]
    assert not any(h.get("kind") == "stall_rescue" for h in ev)
    assert not any(h.get("kind") == "subagent" and str(h.get("auto", "")).startswith("stuck:") for h in ev)
    assert out["result"]["status"] in ("partial", "stalled")


def test_a_resumed_run_follows_the_stored_planner_step_even_if_the_harness_would_now_delegate(store, monkeypatch):
    from prophet_agent.runtime import goal as goal_mod
    tools = {"inspect_data": _tool("inspect_data"), "sandbox_python": _tool("sandbox_python")}
    plans = [{"action": "call_tool", "tool": "inspect_data", "args": {}, "rationale": "look"}, {"action": "finish", "rationale": "done"}]
    mid = store.create_mission("Forecast daily sales", {})
    first = Runtime(store).run(mid, goal_program("Forecast daily sales", tools, KeyedBrain(plans)))
    # Now the harness would delegate at every step (as a larger call allowance can make it do on a resumed part).
    monkeypatch.setattr(goal_mod, "_harness_plan", lambda *a, **k: {"action": "delegate", "auto": "x", "task": "t",
                                                                    "agent_type": "analyst"})
    store.set_status(mid, "running")
    replay = KeyedBrain([], {})
    again = Runtime(store).run(mid, goal_program("Forecast daily sales", tools, replay))
    assert again["status"] == first["status"] and replay.calls == 0, again


# Panel round 20261231-221815 (GOLD): a mission with 56 sub-agents was refused the program's own helper by a cap of 24, four
# times, and was ended as stalled. Owner, 1 January 2027: remove the cap.
def test_a_mission_past_24_sub_agents_can_still_start_one(store):
    rounds = [{"action": "delegate", "rationale": "r", "tasks": [{"task": f"column {r}-{k}"} for k in range(4)]}
              for r in range(7)]
    brain = KeyedBrain([*rounds, {"action": "finish", "rationale": "d"}], {"column ": []})
    _, out = _run(store, goal_program("g", {"sandbox_python": _tool("sandbox_python")}, brain,
                                      GoalConfig(max_iterations=20)))
    history = out["result"]["evidence"]
    refused = [h["error"] for h in history if h.get("kind") == "delegate" and h.get("error")]
    assert not refused, refused[:1]
    assert len({h["agent_id"] for h in history if h.get("kind") == "subagent"}) == 28
