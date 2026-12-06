"""Mission 17 review findings: each test pins one repaired defect so it cannot come back."""
import pytest

from prophet_agent.runtime import a2a
from prophet_agent.runtime.context_workspace import ContextWorkspace
from prophet_agent.runtime.goal import MAIN_CLOSE, _step_made, _untried_step, seed_history
from prophet_agent.tools.context_tool import context_files_tool


def _ws_tool(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    t = context_files_tool(None, "m1", "main", workspace=ws, notebook_id="nb1")
    n = iter(range(10**6))
    return ws, (lambda **a: t.fn(a, f"k-{next(n)}"))


def test_seeded_results_are_numbered_by_their_position_in_the_child_history():
    hist = [{"kind": "tool", "tool": "web_search", "step": s, "args": {}, "result": {"ok": True}} for s in (4, 9, 17)]
    hist.insert(1, {"kind": "tool", "tool": "x", "step": 6, "args": {}, "error": "boom"})
    assert [h["step"] for h in seed_history(hist)] == [1, 2, 3]
    assert all(h["seeded"] for h in seed_history(hist))


def test_report_fails_closed_for_unknown_status_and_has_no_outcome_while_working():
    checked = [{"id": "C1", "text": "x", "status": "met", "evidence": [1]}]
    assert a2a.report("weird", "a1", checked, [], {})["state"] == "TASK_STATE_UNSPECIFIED"
    assert a2a.report("weird", "a1", checked, [], {})["outcome"] == "unknown"
    for status in ("checkpoint", "running", "waiting_user"):
        assert a2a.report(status, "a1", checked, [], {})["outcome"] == "working"
    assert a2a.report("cancelled", "a1", checked, [], {})["outcome"] == "failed"
    assert a2a.report("met", "a1", checked, [], {})["state"] == "TASK_STATE_COMPLETED"


def test_untried_step_matches_whole_phrases_not_substrings():
    hist = [{"kind": "tool", "tool": "web_search", "args": {"query": "RBA cash rate decision 2027 forecast"}}]
    assert _step_made("web_search", "cash rate decision", hist)
    assert not _step_made("web_search", "2027", hist), "a single generic word is not proof the step was made"
    assert not _step_made("web_search", "rate decision 2028", hist)
    assert not _step_made("official_series", "cash rate decision", hist), "another tool did not make this step"
    verdict = {"untried_step": {"tool": "web_search", "what": "cash rate decision"}}
    assert _untried_step(verdict, hist) is None
    verdict = {"untried_step": {"tool": "web_search", "what": "ASX 30 day futures"}}
    assert _untried_step(verdict, hist) == verdict["untried_step"]


def test_lead_close_map_covers_failure_paths():
    assert MAIN_CLOSE["cancelled"] == "cancelled" and MAIN_CLOSE["failed"] == "failed"
    assert MAIN_CLOSE["outcome_unknown"] == "outcome_unknown"


def test_move_onto_a_deleted_path_keeps_that_paths_history(tmp_path):
    ws, call = _ws_tool(tmp_path)
    call(action="write", path="notes/a.md", content="old a", description="a", purpose="p")
    a = call(action="write", path="notes/a.md", content="old a v2", description="a", purpose="p", expected_version=1)
    call(action="delete", path="notes/a.md", expected_version=a["version"])
    call(action="write", path="notes/b.md", content="b", description="b", purpose="p")
    moved = call(action="move", path="notes/b.md", new_path="notes/a.md", expected_version=1)
    assert moved["version"] > a["version"]
    versions = [v["version"] for v in ws.history("m1", "main", "notes/a.md")["versions"]]
    assert 1 in versions and a["version"] in versions, versions


def test_regex_grep_cannot_hang(tmp_path):
    ws, call = _ws_tool(tmp_path)
    call(action="write", path="notes/long.md", content="a" * 5000 + "!", description="d", purpose="p")
    with pytest.raises(Exception) as exc:
        call(action="grep", pattern="(a+)+b", regex=True)
    assert "regular expression" in str(exc.value) or "nests" in str(exc.value) or "backtrack" in str(exc.value)


def test_string_booleans_are_refused(tmp_path):
    ws, call = _ws_tool(tmp_path)
    call(action="write", path="notes/x.md", content="Alpha", description="d", purpose="p")
    with pytest.raises(Exception, match="true or false"):
        call(action="grep", pattern="alpha", case_sensitive="false")


def test_manifest_lists_files_even_with_a_long_index_file(tmp_path):
    ws, call = _ws_tool(tmp_path)
    call(action="write", path="MEMORY.md", content="\n".join("x" * 200 for _ in range(40)), description="index", purpose="p")
    for k in range(5):
        call(action="write", path=f"findings/f{k}.md", content="c", description=f"finding {k}", purpose="p")
    text = ws.manifest([("m1", "mission")], max_chars=3500)
    assert "findings/f" in text and len(text) <= 3500


def test_lead_session_closes_after_the_pending_tools_override(tmp_path):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.runtime.capabilities import selected_capabilities
    from prophet_agent.runtime.goal import GoalConfig, goal_program
    from prophet_agent.runtime.runner import Runtime, Tool
    from prophet_agent.runtime.store import Store
    from tests.prophet_agent.test_capability_loading import Brain
    tool = Tool("probe", lambda a, k: {}, True, doc="probe(): check")
    selected = selected_capabilities("[/probe](prophet:tool/probe)", {"probe": tool})
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("check", {})
    out = Runtime(store).run(mid, goal_program("check", {"probe": tool}, Brain([]),
                                               GoalConfig(max_iterations=3, selections=tuple(selected), auto_delegate=False)))
    assert out["result"]["pending_tools"] == ["probe"]
    lead = AgentSessions(store).get(mid, "main")["status"]
    assert lead != "completed", "a lead whose selected tools never ran is not completed"


def test_a_resume_replayed_after_the_status_moved_is_a_no_op(tmp_path):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.runtime.store import Store
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("g", {})
    s = AgentSessions(store)
    s.create(mid, "a1", agent_type="researcher", brief="b", status="running")
    s.transition(mid, "a1", "completed")
    s.resume(mid, "a1", "b2", idem_key="r-1")
    s.transition(mid, "a1", "partial")
    s.resume(mid, "a1", "b2", idem_key="r-1")       # a crash replay: same key, new status, must not conflict
    assert [e["kind"] for e in s.transcript(mid, "a1")["items"]].count("resumed") == 1
