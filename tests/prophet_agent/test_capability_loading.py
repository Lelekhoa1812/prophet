"""Selection contracts are enforced by the runtime rather than model compliance."""
from dataclasses import replace

import pytest

from prophet_agent.runtime.capabilities import expand_selections, load_tools_tool, selected_capabilities, tool_lines
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import Runtime, Tool
from prophet_agent.runtime.store import Store, purge_missions
from prophet_agent.skills import list_skills, read_skill


class Brain:
    def __init__(self, plans):
        self.plans = iter(plans)
        self.seen = []

    def decide(self, messages, schema, name):
        self.seen.append((name, messages))
        if name == "plan":
            return next(self.plans, {"action": "finish", "rationale": "done"})
        return {"verdict": "met", "reason": "complete", "answer": "The requested check is complete."}


def test_typed_commands_resolve_like_picker_links_but_code_and_paths_do_not():
    tools = {"inspect_data": Tool("inspect_data", lambda a, k: {}, True)}
    assert expand_selections("Use /handover and /inspect_data", tools) == (
        "Use [/handover](prophet:skill/handover) and [/inspect_data](prophet:tool/inspect_data)")
    text = "`/handover` https://host/handover /tmp/handover [/handover](prophet:skill/handover)"
    assert expand_selections(text, tools) == text
    text = "```text\n/handover\n``` /agents compare methods"
    assert expand_selections(text, tools) == text
    assert expand_selections("/notes and /unrecognised", tools) == "/notes and /unrecognised"


def test_every_selected_skill_loads_fully_and_replays_its_snapshot(tmp_path):
    picks = list_skills()
    text = " ".join(f"[/read](prophet:skill/{s['name']})" for s in picks)
    selected = selected_capabilities(text, {})
    assert len(selected) == len(picks) > 3
    assert all(row["body"] == read_skill(row["name"]) for row in selected)
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission(text, {})
    brain = Brain([])
    cfg = GoalConfig(max_iterations=2, selections=tuple(selected))
    out = Runtime(store).run(mid, goal_program("follow the selected playbooks", {}, brain, cfg))
    assert out["status"] == "completed"
    prompt = brain.seen[0][1][1]["content"]
    for item in selected:
        assert item["body"] in prompt
    events = store.events(mid)
    assert len([e for e in events if e["kind"] == "capability.loaded"]) == len(selected)
    replay = Brain([])
    changed = replace(cfg, selections=tuple({**s, "body": "CHANGED"} for s in selected))
    again = Runtime(store).run(mid, goal_program("follow the selected playbooks", {}, replay, changed))
    assert again["status"] == "completed" and not replay.seen


def test_selected_tool_cannot_be_silently_skipped_then_executes_once(tmp_path):
    calls = []
    tool = Tool("probe", lambda args, key: calls.append(args) or {"checked": args["nonce"]}, True, doc="probe(nonce): check nonce")
    selection = selected_capabilities("[/probe](prophet:tool/probe)", {"probe": tool})
    brain = Brain([{"action": "finish", "rationale": "skip it"},
                   {"action": "call_tool", "tool": "probe", "args": {"nonce": "canary"}, "rationale": "run"},
                   {"action": "finish", "rationale": "done"}])
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("check", {})
    cfg = GoalConfig(max_iterations=4, selections=tuple(selection), auto_delegate=False)
    out = Runtime(store).run(mid, goal_program("check", {"probe": tool}, brain, cfg))
    assert out["status"] == "completed", out
    assert calls == [{"nonce": "canary"}]
    assert any(h["kind"] == "selection_required" for h in out["result"]["evidence"])
    again = Runtime(store).run(mid, goal_program("check", {"probe": tool}, Brain([]), cfg))
    assert again["status"] == "completed" and len(calls) == 1


def test_hostile_finish_or_failed_tool_is_not_completion(tmp_path):
    def fail(args, key):
        raise RuntimeError("unavailable input")
    tool = Tool("probe", fail, True, doc="probe(): check")
    selected = selected_capabilities("[/probe](prophet:tool/probe)", {"probe": tool})
    store = Store(tmp_path / "m.sqlite")
    for plans in ([], [{"action": "call_tool", "tool": "probe", "args": {}, "rationale": "try"}]):
        mid = store.create_mission("check", {})
        out = Runtime(store).run(mid, goal_program("check", {"probe": tool}, Brain(plans),
            GoalConfig(max_iterations=3, selections=tuple(selected), auto_delegate=False)))
        assert out["status"] == "checkpoint", out
        assert out["result"]["pending_tools"] == ["probe"]


def test_discovery_cannot_widen_tools_and_defers_large_contracts():
    tools = {f"operation_{i}": Tool(f"operation_{i}", lambda a, k: {}, True,
                                  doc="Arguments: " + "detail " * 1000) for i in range(100)}
    loader = load_tools_tool(tools)
    prompt = tool_lines({**tools, "load_tools": loader}, [])
    assert len(prompt) < 30000
    result = loader.fn({"names": ["operation_7"]}, "key")
    assert result["tools"][0]["contract"] == tools["operation_7"].doc
    with pytest.raises(ValueError, match="unknown tool"):
        loader.fn({"names": ["not_permitted"]}, "key")
    with pytest.raises(ValueError, match="unavailable"):
        selected_capabilities("[/x](prophet:tool/not_permitted)", tools)
    loaded = tool_lines(tools, [{"kind": "tool", "tool": "load_tools", "result": result}])
    assert tools["operation_7"].doc in loaded


def test_purge_removes_child_sessions_context_and_search_indexes(tmp_path):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.runtime.context_workspace import ContextWorkspace
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("check", {})
    workspace = ContextWorkspace(store)
    workspace.write(mid, "main", "audit/test.md", "search canary", "Audit", "Retain findings", mutation_key="write")
    sessions = AgentSessions(store)
    sessions.create(mid, "main", mode="lead", agent_type="orchestrator", brief="check")
    sessions.create(mid, "a1", agent_type="general", brief="check")
    sessions.send(mid, "a1", "main", "report", idem_key="report")
    with store._tx() as c:
        purge_missions(c, [mid])
    tables = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for name in ("missions", "child_agents", "child_agent_events", "child_agent_messages", "context_files",
                 "context_files_fts", "context_files_trigram", "context_mutations"):
        if name in tables:
            assert store.conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == 0, name


def test_every_sub_agent_role_starts_with_its_contracts_in_full():
    """Missions FOURDAY and SOCIALBAN: each researcher spent its first step loading contracts for tools it already had."""
    from prophet_agent.runtime import agents, capabilities
    from prophet_agent.tools import default_tools
    tools = default_tools()
    assert "[deferred contract]" in capabilities.tool_lines(tools, []) or "names only below" in capabilities.tool_lines(tools, [])
    for name, role in agents.TYPES.items():
        if role.tools == ("*",):
            continue
        own = agents.allowed(role, tools)
        listing = capabilities.tool_lines(own, [])
        assert "deferred" not in listing and "nothing to load" in listing, name
        assert all(t.doc in listing for t in own.values()), name


def test_a_deferred_listing_does_not_require_a_load_before_the_call():
    from prophet_agent.runtime import capabilities
    from prophet_agent.tools import default_tools
    listing = capabilities.tool_lines(default_tools(), [])
    assert "deferred" in listing
    assert "before calling it" not in listing
    assert "load_tools" in listing
