import json

import pytest

from prophet_agent.api.service import MissionService
from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.store import Store


def service(tmp_path):
    svc = MissionService(tmp_path / "side.sqlite", lambda *a, **k: None, {}, tools_factory=lambda *a, **k: {})
    return svc


def test_side_creation_is_idempotent_and_independent_of_notebook_turn(tmp_path):
    svc = service(tmp_path)
    try:
        nb = svc.notebooks.create("test")
        parent = svc.create_turn(nb["id"], "Root task")
        child = svc.create_side_mission(parent, "Check one detail", "composer:turn-1:btw-0")
        assert child == svc.create_side_mission(parent, "Check one detail", "composer:turn-1:btw-0")
        mission = svc.store.mission(child)
        assert mission["notebook_id"] is None
        assert svc.store.side_link(child)["root_mission_id"] == parent
        assert "Check one detail" in mission["goal"]
        with pytest.raises(ValueError, match="different goal"):
            svc.create_side_mission(parent, "Different request", "composer:turn-1:btw-0")
        with pytest.raises(Exception):
            svc.create_turn(nb["id"], "second notebook turn")
    finally:
        svc.close()


def test_side_completion_notification_and_inbox_are_durable_and_once(tmp_path):
    svc = service(tmp_path)
    try:
        root = svc.create("Root")
        sessions = AgentSessions(svc.store)
        sessions.create(root, "main", agent_type="lead", brief="root")
        side = svc.create_side_mission(root, "Side task", "req-1")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed',answer_json=? WHERE id=?",
                      (json.dumps({"answer": "Finding", "evidence": [{"private": "large ledger"}]}), side))
        from prophet_agent.api.side_agents import notify_completion
        assert notify_completion(svc.store, side)
        assert not notify_completion(svc.store, side)
        event = [e for e in svc.store.events(root) if e["kind"] == "side.completed"]
        assert len(event) == 1 and event[0]["payload"]["answer"] == "Finding"
        inbox = sessions.inbox(root, "main")
        assert len(inbox["items"]) == 1
        assert inbox["items"][0]["body"]["text"] == "Finding"
        reopened = Store(tmp_path / "side.sqlite")
        try:
            assert reopened.side_link(side)["notified_at"] is not None
            assert len([e for e in reopened.events(root) if e["kind"] == "side.completed"]) == 1
        finally:
            reopened.close()
    finally:
        svc.close()


def test_side_lifecycle_blocks_rewind_and_notebook_delete_until_inactive(tmp_path):
    svc = service(tmp_path)
    try:
        nb = svc.notebooks.create("test")
        parent = svc.create_turn(nb["id"], "Root task")
        side = svc.create_side_mission(parent, "Inspect current evidence", "req")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed' WHERE id=?", (parent,))
        with pytest.raises(Exception, match="side request"):
            svc.checkpoints.rewind_notebook(nb["id"], parent)
        with pytest.raises(ValueError, match="side request"):
            svc.notebooks.delete(nb["id"])
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed' WHERE id=?", (side,))
        rewind = svc.checkpoints.rewind_notebook(nb["id"], parent)
        assert side in svc.store.side_link(side)["side_mission_id"]
        svc.checkpoints.undo_rewind(rewind["rewind_id"])
        svc.notebooks.delete(nb["id"])
        with pytest.raises(KeyError):
            svc.store.mission(side)
    finally:
        svc.close()


def test_side_policy_applies_and_budget_does_not_copy_parent_execution_state(tmp_path):
    svc = service(tmp_path)
    try:
        nb = svc.notebooks.create("restricted")
        parent = svc.create_turn(nb["id"], "Root task")
        svc.set_sharing(nb["id"], {"web_research": False})
        side = svc.create_side_mission(parent, "Side task", "req")
        budget = svc.store.mission(side)["budget"]
        assert not {"segment", "finish_now", "auto_continued", "capability_selections"} & budget.keys()
        tools = svc.tools_for(svc.store.mission(side))
        assert not any(name in tools for name in __import__("prophet_agent.api.sharing", fromlist=["RESEARCH_TOOL_NAMES"]).RESEARCH_TOOL_NAMES)
    finally:
        svc.close()


def test_recovery_retries_old_created_and_already_interrupted_sides(tmp_path, monkeypatch):
    svc = service(tmp_path)
    try:
        root = svc.create("Root")
        old_created = svc.create_side_mission(root, "Created before endpoint crash", "req-created")
        interrupted = svc.create_side_mission(root, "Interrupted earlier", "req-interrupted")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET updated=? WHERE id=?", (__import__("time").time() - 20, old_created))
            c.execute("UPDATE missions SET status='interrupted' WHERE id=?", (interrupted,))
        starts = []
        monkeypatch.setattr(svc, "start", lambda mid: starts.append(mid))
        svc._resume_interrupted_sides()
        assert set(starts) == {old_created, interrupted}
        # Freshly-created missions retain the five-second startup grace.
        fresh = svc.create_side_mission(root, "Just created", "req-fresh")
        starts.clear()
        svc._resume_interrupted_sides()
        assert set(starts) == {old_created, interrupted}
        assert fresh not in starts
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed' WHERE id=?", (old_created,))
        # A prior policy refusal remains durable and gets another chance on the next sweep.
        attempts = []
        def refuse_once(mid):
            attempts.append(mid)
            if len(attempts) == 1:
                from prophet_agent.api.sharing import PolicyRefused
                raise PolicyRefused("temporarily disallowed")
        monkeypatch.setattr(svc, "start", refuse_once)
        svc._resume_interrupted_sides([interrupted])
        svc._resume_interrupted_sides([interrupted])
        assert attempts == [interrupted, interrupted]
    finally:
        svc.close()


def test_missing_provider_during_startup_keeps_side_durable_and_retryable(tmp_path, monkeypatch):
    db = tmp_path / "side.sqlite"
    first = MissionService(db, lambda: None, {}, tools_factory=lambda *a, **k: {})
    root = first.create("Root")
    side = first.create_side_mission(root, "Retry when provider is configured", "req")
    with first.store._tx() as c:
        c.execute("UPDATE missions SET updated=? WHERE id=?", (__import__("time").time() - 20, side))
    first.close()
    first.store.close()

    from prophet_agent.nim.errors import NotConfigured
    restored = MissionService(db, lambda: (_ for _ in ()).throw(NotConfigured("provider missing")), {},
                              tools_factory=lambda *a, **k: {})
    try:
        assert restored.store.mission(side)["status"] == "created"
        started = []
        monkeypatch.setattr(restored, "start", lambda mid: started.append(mid))
        restored._resume_interrupted_sides()
        assert started == [side]
    finally:
        restored.close()


def test_notebook_context_includes_bounded_side_answers_only_for_visible_roots(tmp_path):
    svc = service(tmp_path)
    try:
        nb = svc.notebooks.create("test")
        root = svc.create_turn(nb["id"], "Find the main answer")
        side = svc.create_side_mission(root, "Check one detail", "req")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed',answer_json=? WHERE id=?",
                      (json.dumps({"answer": "Side finding"}), side))
            c.execute("UPDATE missions SET status='completed',answer_json=? WHERE id=?",
                      (json.dumps({"answer": "Root finding"}), root))
        later = svc.create_turn(nb["id"], "Follow up")
        future_side = svc.create_side_mission(later, "Future detail", "req-future")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed' WHERE id=?", (later,))
            c.execute("UPDATE missions SET status='completed',answer_json=? WHERE id=?",
                      (json.dumps({"answer": "Future finding"}), future_side))
        context = svc.notebooks.context(nb["id"], before_seq=svc.store.mission(later)["seq"])
        assert f"[{side}] (completed)" in context
        assert "Side finding" in context
        assert future_side not in context
        assert "Future finding" not in context
        rewind = svc.checkpoints.rewind_notebook(nb["id"], root)
        after_rewind = svc.create_turn(nb["id"], "New branch")
        context = svc.notebooks.context(nb["id"], before_seq=svc.store.mission(after_rewind)["seq"])
        assert side not in context
        assert "Side finding" not in context
    finally:
        svc.close()


def test_delete_root_refuses_live_side_and_purges_inactive_children(tmp_path):
    svc = service(tmp_path)
    try:
        root = svc.create("Root")
        child = svc.create_side_mission(root, "Side", "req")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed' WHERE id=?", (root,))
        with pytest.raises(ValueError, match="side request still running"):
            svc.delete(root)
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed' WHERE id=?", (child,))
        svc.delete(root)
        with pytest.raises(KeyError):
            svc.store.mission(child)
    finally:
        svc.close()


def test_mission17_a_finished_side_answer_is_filed_in_full_in_the_notebook_workspace(tmp_path):
    from prophet_agent.api.side_agents import notify_completion
    from prophet_agent.runtime.context_workspace import ContextWorkspace
    svc = service(tmp_path)
    try:
        nb = svc.notebooks.create("test")
        root = svc.create_turn(nb["id"], "Root task")
        side = svc.create_side_mission(root, "What is the RBA cash rate?", "req-9")
        long_answer = "The cash rate is 3.85 per cent. " + "Detail. " * 300
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status='completed',answer_json=? WHERE id=?", (json.dumps({"answer": long_answer}), side))
        assert notify_completion(svc.store, side)
        ws = ContextWorkspace(svc.store)
        got = ws.read(f"nb:{nb['id']}", f"sides/{side}.md", scope="shared", max_chars=100000) if "max_chars" in \
            ws.read.__code__.co_varnames else ws.read(f"nb:{nb['id']}", f"sides/{side}.md", scope="shared")
        assert got["content"].startswith("# Side request") and "What is the RBA cash rate?" in got["content"]
        assert ws.grep(f"nb:{nb['id']}", "3.85 per cent")["matches"]
        assert not notify_completion(svc.store, side)                 # once only; the file is not written twice
        assert ws.history(f"nb:{nb['id']}", "shared", f"sides/{side}.md")["current_version"] == 1
    finally:
        svc.close()


@pytest.mark.parametrize("ended,agent_row", [("completed", "completed"), ("partial", "completed_with_gaps"),
                                             ("stalled", "completed_with_gaps"), ("impossible", "completed_with_gaps"),
                                             ("failed", "failed"), ("cancelled", "cancelled")])
def test_mission19_a_finished_side_agent_never_reads_partial_or_stalled(tmp_path, ended, agent_row):
    """Owner, 2026-12-07: side agents read 'partial' or 'stalled' under a root that had closed."""
    svc = service(tmp_path)
    try:
        root = svc.create("Root")
        sessions = AgentSessions(svc.store)
        sessions.create(root, "main", agent_type="lead", brief="root")
        side = svc.create_side_mission(root, "Side task", "req-2")
        with svc.store._tx() as c:
            c.execute("UPDATE missions SET status=?,answer_json=? WHERE id=?", (ended, json.dumps({"answer": "Finding"}), side))
        from prophet_agent.api.side_agents import notify_completion
        assert notify_completion(svc.store, side)
        assert sessions.get(root, f"side:{side}")["status"] == agent_row
    finally:
        svc.close()
