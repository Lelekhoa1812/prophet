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


def test_a_later_turn_resumes_an_agent_of_an_earlier_turn(tmp_path):
    from tests.prophet_agent.api.test_activity_panel import LaneBrain, _client
    from prophet_agent.runtime.goal import earlier_turn_report

    class Turn2(LaneBrain):
        def __init__(self):
            super().__init__()
            self.lead = [{"action": "delegate", "rationale": "continue it", "task": "keep going on market pricing",
                          "agent_type": "researcher", "resume": "t1.a2"}, {"action": "finish", "rationale": "done"}]

    client, service = _client(tmp_path)
    nb = client.post("/api/notebooks", json={"title": "resume"}).json()["id"]
    first = client.post(f"/api/notebooks/{nb}/turns", json={"goal": "What will the RBA cash rate be?"}).json()["id"]
    service.wait(first, timeout=20)
    seq = service.store.conn.execute("SELECT seq FROM missions WHERE id=?", (first,)).fetchone()[0]
    ctx_text = service.notebooks.context(nb)
    assert f"t{seq}.a1" in ctx_text and f"t{seq}.a2" in ctx_text, ctx_text

    service.brain_factory = lambda: Turn2()
    second = client.post(f"/api/notebooks/{nb}/turns", json={"goal": "And the market path?"}).json()["id"]
    service.wait(second, timeout=20)
    got = earlier_turn_report(service.store, second, f"t{seq}.a2")
    assert isinstance(got, dict) and got["agent_id"] == "a2" and got["evidence"]
    assert "no earlier turn" in earlier_turn_report(service.store, second, "t99.a1")
    assert "no sub-agent a9" in earlier_turn_report(service.store, second, f"t{seq}.a9")
    started = [e["payload"] for e in service.store.events(second) if e["kind"] == "agent.started"]
    assert started and started[0]["agent_id"] == "a1" and started[0]["resumed"] is True, started
    from prophet_agent.runtime.agent_sessions import AgentSessions
    report = AgentSessions(service.store).transcript(second, "a1", limit=200)["items"]
    final = [e for e in report if e["kind"] == "report"][-1]["payload"]
    assert any(h.get("tool") == "analyst_skill" for h in final["evidence"]), "the earlier agent's steps carried over"


def test_default_criterion_is_met_for_a_met_agent_with_its_own_successful_call():
    hist = [{"kind": "tool", "tool": "web_search", "seeded": True, "args": {}, "result": {"x": 1}},
            {"kind": "tool", "tool": "web_search", "args": {"q": "a"}, "result": {"x": 1}}]
    got = a2a.check_criteria({}, None, hist, run_status="met")
    assert got[0]["status"] == "met" and got[0]["derived"] and got[0]["evidence"] == "step 2"
    assert a2a.outcome(got) == "completed"
    assert a2a.check_criteria({}, None, hist, run_status="partial")[0]["status"] == "open"
    assert a2a.check_criteria({}, None, hist, run_status="met", unsourced=True)[0]["status"] == "open"
    assert a2a.check_criteria({}, None, hist[:1], run_status="met")[0]["status"] == "open", "only the lead's seeded result"
    assert a2a.check_criteria({"done_when": ["x"]}, None, hist, run_status="met")[0]["status"] == "open", "set criteria need marks"


def test_a_sub_agent_is_not_gated_on_the_leads_forecast():
    from prophet_agent.runtime import contracts
    from prophet_agent.runtime.goal import _gated_history
    fc = {"kind": "tool", "tool": "timesfm_forecast", "seeded": True, "args": {"values": [1, 2, 3]},
          "result": {"ok": True, "point": [1], "q10": [0], "q90": [2]}}
    own_search = {"kind": "tool", "tool": "web_search", "args": {}, "result": {"ok": True}}
    hist = [fc, own_search]
    assert contracts._forecast_record(fc) is not None
    assert _gated_history(hist, 1) == [own_search]
    own_fc = {**fc, "seeded": False}
    assert _gated_history([own_fc, own_search], 1) == [own_fc, own_search], "its own forecast is still gated"
    assert _gated_history(hist, 0) == hist


def test_a_stalled_lane_that_asked_to_finish_ends_met_with_limits_only_when_sourced():
    from prophet_agent.runtime.goal import _stall_settles
    own = {"kind": "tool", "tool": "web_fetch", "args": {"url": "u"}, "result": {"text": "cash rate 3.85 per cent"}}
    ev = {"kind": "evaluation", "verdict": "not_met"}
    v = {"verdict": "not_met", "answer": "The cash rate is 3.85 per cent.", "reason": "Table 5.1 missing"}
    assert _stall_settles(v, [own]) is None, "never asked to finish and judged short: partial"
    assert _stall_settles(v, [own, ev]) == v["answer"]
    assert _stall_settles({**v, "verdict": "met"}, [own]) == v["answer"]
    assert _stall_settles({**v, "answer": "The cash rate is 9.99 per cent."}, [own, ev]) is None, "unsourced figure"
    assert _stall_settles({**v, "verdict": "impossible"}, [own, ev]) is None
    assert _stall_settles({**v, "answer": ""}, [own, ev]) is None
    seeded = {**own, "seeded": True}
    assert _stall_settles(v, [seeded, ev]) is None, "only the lead's results: no work of its own"


def test_a_mission_that_ends_closes_its_open_agent_sessions(tmp_path):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.runtime.store import Store
    store = Store(tmp_path / "m.sqlite")
    s = AgentSessions(store)
    for final, running_to, created_to in (("completed", "partial", "cancelled"), ("cancelled", "cancelled", "cancelled"),
                                          ("failed", "failed", "failed"), ("checkpoint", "checkpoint", "cancelled")):
        mid = store.create_mission("g", {})
        s.create(mid, "a1", agent_type="researcher", brief="b", status="running")
        s.create(mid, "a2", agent_type="researcher", brief="b")
        s.create(mid, "a3", agent_type="researcher", brief="b", status="running")
        s.transition(mid, "a3", "completed")
        store.set_status(mid, final)
        assert s.get(mid, "a1")["status"] == running_to, final
        assert s.get(mid, "a2")["status"] == created_to, final
        assert s.get(mid, "a3")["status"] == "completed", "a closed agent is not touched"
        why = [e for e in s.transcript(mid, "a1", limit=50)["items"] if e["kind"] == "status"][-1]["payload"]
        assert final in why["reason"]


def test_the_panel_reads_a_delegated_agents_report_from_its_session(tmp_path):
    from prophet_agent.api import activity
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.runtime.store import Store
    store = Store(tmp_path / "m.sqlite")
    mid = store.create_mission("g", {})
    s = AgentSessions(store)
    s.create(mid, "a1", agent_type="researcher", brief="b", status="running")
    s.append(mid, "a1", "report", {"kind": "subagent", "agent_id": "a1", "status": "partial", "answer": "found x",
                                   "evidence": [{"big": "x" * 1000}], "report": {"state": "TASK_STATE_COMPLETED"}})
    got = activity._session_reports(store, mid)["a1"]
    assert got["status"] == "partial" and got["report"]["state"] == "TASK_STATE_COMPLETED" and "evidence" not in got
    rows = activity._agents([], {}, "completed", activity._session_reports(store, mid))
    # Mission 19: under a closed mission a partial report with an answer reads "completed_with_gaps", not "partial".
    assert rows[0]["status"] == "completed_with_gaps"
    assert activity._agents([], {}, "running", activity._session_reports(store, mid))[0]["status"] == "partial"


def test_a_dead_page_names_same_site_pages_the_agent_already_saw():
    from prophet_agent.runtime.goal import _DEAD_PAGE, _known_pages
    hist = [
        {"kind": "tool", "tool": "web_research", "args": {}, "result": {"sources": [
            {"url": "https://www.rba.gov.au/monetary-policy/rba-board-minutes/2026/", "title": "Minutes"},
            {"url": "https://www.rba.gov.au/statistics/cash-rate/", "title": "Cash rate"},
            {"url": "https://www.ecb.europa.eu/press/", "title": "ECB"},
            {"url": "https://www.rba.gov.au/monetary-policy/dead-page.html", "title": "x"}]}},
        {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.rba.gov.au/monetary-policy/dead-page.html"},
         "error": "this address already answered HTTP 404 in this mission"}]
    args = {"url": "https://www.rba.gov.au/monetary-policy/guessed.html"}
    got = _known_pages(args, hist)
    assert got == ["https://www.rba.gov.au/monetary-policy/rba-board-minutes/2026/",
                   "https://www.rba.gov.au/statistics/cash-rate/"], got
    assert _DEAD_PAGE.search("this address already answered HTTP 404 in this mission")
    assert _known_pages({"url": ""}, hist) == []


def test_criteria_marks_are_required_when_the_lead_set_done_when():
    from prophet_agent.runtime.goal import GoalConfig, SUB_EVAL_SCHEMA, sub_eval_schema
    assert sub_eval_schema(GoalConfig()) is SUB_EVAL_SCHEMA and "criteria" not in SUB_EVAL_SCHEMA["required"]
    got = sub_eval_schema(GoalConfig(done_when=("a", "b")))
    assert "criteria" in got["required"] and got["properties"]["criteria"]["minItems"] == 2


def test_a_blocked_page_names_other_pages_or_says_the_site_refuses_and_render_is_refused_too():
    from prophet_agent.runtime.goal import _dead_page_help
    hist = [{"kind": "tool", "tool": "web_research", "args": {}, "result": {"sources": [
        {"url": "https://www.cbo.gov/topics/budget", "title": "Budget"}]}}]
    obs = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.cbo.gov/publication/60870", "render": True},
           "error": "this address already answered HTTP 403 in this mission; do not fetch it again. Choose another page or source"}
    _dead_page_help(obs, hist)
    assert "https://www.cbo.gov/topics/budget" in obs["error"] and "render does not change the address" in obs["error"]
    alone = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.cbo.gov/publication/60870"},
             "error": "this address already answered HTTP 403 in this mission; do not fetch it again."}
    _dead_page_help(alone, [])
    assert "refuses automated reads" in alone["error"] and "render" not in alone["error"]
    fine = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://x.org/a"}, "error": "timed out"}
    _dead_page_help(fine, hist)
    assert fine["error"] == "timed out"


def test_a_research_digest_names_the_sites_asked_for_that_gave_no_source():
    from prophet_agent.runtime.goal import _research_delivered
    res = {"queries": ["site:abs.gov.au \"Retail Trade\" 2026", "site:rba.gov.au cash rate", "plain words"],
           "sources": [{"id": "S1", "url": "https://www.rba.gov.au/statistics/cash-rate/", "title": "Cash rate", "date": "2026-12-01",
                        "passages": []},
                       {"id": "S2", "url": "https://business.gov.au/planning", "title": "Business", "passages": []}]}
    got = _research_delivered(res)
    assert len(got["site_misses"]) == 1 and got["site_misses"][0].startswith("abs.gov.au: no source read came from this site")
    assert "web_fetch" in got["site_misses"][0]
    assert "site_misses" not in _research_delivered({"queries": ["site:rba.gov.au cash rate"], "sources": res["sources"][:1]})
