from __future__ import annotations

from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.context_workspace import ContextWorkspace
from prophet_agent.runtime.store import Store


def test_wipe_ledger_removes_children_side_links_and_workspace_indexes_then_remains_usable(tmp_path):
    store = Store(tmp_path / "clear.sqlite")
    parent = store.create_mission("parent", {})
    side = store.create_mission("side", {}, side_parent_id=parent, side_root_id=parent,
                                side_request_key="request-1")

    sessions = AgentSessions(store)
    sessions.create(parent, "a1", agent_type="general", brief="parent worker")
    sessions.create(parent, "a2", parent_agent_id="a1", agent_type="general", brief="child worker")
    sessions.append(parent, "a1", "note", {"test": True}, idem_key="event-1")
    message = sessions.send(parent, "a1", "a2", {"text": "synthetic"}, idem_key="message-1")
    sessions.acknowledge(parent, "a2", [message["seq"]])

    workspace = ContextWorkspace(store)
    workspace.write(parent, "main", "notes/start.md", "The evergreen marker is here.",
                    "Initial notes", "Fixture used to populate the search index")
    workspace.write(parent, "shared", "notes/team.md", "Shared fixture marker.",
                    "Shared notes", "Fixture used to populate shared search")
    assert workspace.search(parent, "evergreen marker", scope="main")
    assert workspace.search(parent, "fixture marker", scope="shared")

    # A run that is created and not yet started counts as active, so the wipe refuses it (audit F-09); both must have ended.
    for mission in (parent, side):
        store.set_status(mission, "completed")
    removed = store.wipe_ledger()
    assert removed["missions"] == 2
    for table in (
        "missions", "events", "side_missions", "child_agents", "child_agent_events",
        "child_agent_messages", "child_agent_message_reads", "context_files", "context_mutations",
        "context_files_fts", "context_files_trigram",
    ):
        assert store.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    # FTS5 internal tables remain intact and empty; a post-clear write can be indexed and searched.
    shadow_names = [r[0] for r in store.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'context_files_trigram_%'")]
    assert shadow_names
    assert not store.conn.in_transaction

    next_mission = store.create_mission("after clear", {})
    next_workspace = ContextWorkspace(store)
    next_workspace.write(next_mission, "main", "new.md", "Post-clear needle works.",
                         "New file", "Confirms the FTS index remains healthy")
    found = next_workspace.search(next_mission, "post-clear needle", scope="main")
    assert len(found) == 1
    assert found[0]["path"] == "new.md"
    next_workspace.close()
    workspace.close()
    sessions.close()
    store.close()
