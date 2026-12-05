import pytest
import json

from prophet_agent.runtime.agent_sessions import AgentSessions
from prophet_agent.runtime.store import Store
from prophet_agent.tools.agent_messages_tool import AGENT_MESSAGES_SPEC, agent_messages_tool


def setup(path):
    store = Store(path)
    mission = store.create_mission("goal", {})
    sessions = AgentSessions(store)
    sessions.create(mission, "main", mode="lead", agent_type="lead", brief="lead context")
    sessions.create(mission, "a1", parent_agent_id="main", agent_type="researcher",
                    brief="You are sub-agent a1.\n\nTask: Find sources.\nFull private instructions here.")
    sessions.create(mission, "a2", parent_agent_id="main", agent_type="analyst", brief="Task: Analyse table.")
    return store, mission, sessions


def call(tool, args, key="k1"):
    return tool.fn(args, key)


def test_sender_and_mission_are_bound_and_duplicate_send_is_idempotent(tmp_path):
    store, mission, sessions = setup(tmp_path / "state.db")
    tool = agent_messages_tool(sessions, mission, "a1")
    sent = call(tool, {"action": "send", "to": "a2", "text": "Found a source."}, "stable-call")
    again = call(tool, {"action": "send", "to": "a2", "text": "Found a source."}, "stable-call")
    assert again == sent
    msg = sessions.inbox(mission, "a2")["items"][0]
    assert msg["sender"] == "a1" and msg["body"]["text"] == "Found a source."
    with pytest.raises(ValueError, match="unknown arguments"):
        call(tool, {"action": "send", "to": "a2", "text": "spoof", "sender": "main"})
    other_mission = store.create_mission("other", {})
    sessions.create(other_mission, "foreign", agent_type="analyst", brief="other mission")
    with pytest.raises(ValueError, match="unknown agent"):
        call(tool, {"action": "send", "to": "foreign", "text": "cross mission"})
    store.close()


def test_inbox_is_replay_safe_and_deduplicated_read_state_is_optional(tmp_path):
    store, mission, sessions = setup(tmp_path / "state.db")
    parent = agent_messages_tool(sessions, mission, "main")
    child = agent_messages_tool(sessions, mission, "a1")
    call(child, {"action": "send", "to": "main", "text": "Question for lead."}, "question")
    first = call(parent, {"action": "inbox", "limit": 10})
    replay = call(parent, {"action": "inbox", "limit": 10})
    assert first == replay
    assert first["items"][0]["read"] is False
    call(parent, {"action": "inbox", "mark_read": True})
    assert call(parent, {"action": "inbox", "unread_only": True})["items"] == []
    # Unsupported args are refused; the tool cannot make itself impersonate a sibling.
    with pytest.raises(ValueError, match="unknown arguments"):
        call(child, {"action": "inbox", "scope": "a2"})
    store.close()


def test_roster_is_compact_paginated_and_transcript_visibility_is_scoped(tmp_path):
    store, mission, sessions = setup(tmp_path / "state.db")
    child = agent_messages_tool(sessions, mission, "a1")
    parent = agent_messages_tool(sessions, mission, "main")
    roster = call(child, {"action": "roster", "limit": 2})
    assert len(roster["items"]) == 2
    assert roster["next_cursor"] == "a2"
    roster2 = call(child, {"action": "list", "after_agent_id": roster["next_cursor"]})
    assert [x["agent_id"] for x in roster2["items"]] == ["main"]
    a1 = roster["items"][0]
    assert "Full private instructions" not in repr(roster)
    assert a1["task"] == "Find sources."
    created_seq = sessions.transcript(mission, "a2")["items"][0]["seq"]
    sessions.append(mission, "a2", "partial_report", {"report": "R" * 40_000})
    with pytest.raises(ValueError, match="read only your own transcript"):
        call(child, {"action": "transcript", "agent_id": "a2"})
    bounded = call(parent, {"action": "transcript", "agent_id": "a2", "after_seq": created_seq, "max_chars": 512})
    assert bounded["items"][0]["truncated"] is True
    assert len(json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))) <= 512
    store.close()


def test_roster_and_messages_persist_after_reopen(tmp_path):
    path = tmp_path / "state.db"
    store, mission, sessions = setup(path)
    child = agent_messages_tool(sessions, mission, "a1")
    call(child, {"action": "send", "to": "a2", "text": "Persist me."}, "message-key")
    store.close()

    reopened = AgentSessions(path)
    assert [x["agent_id"] for x in call(agent_messages_tool(reopened, mission, "main"), {"action": "roster"})["items"]] == [
        "a1", "a2", "main"]
    inbox = call(agent_messages_tool(reopened, mission, "a2"), {"action": "inbox"})
    assert inbox["items"][0]["body"]["text"] == "Persist me."
    assert AGENT_MESSAGES_SPEC["name"] == "agent_messages"
    reopened.close()


def test_clipped_mark_read_page_does_not_ack_messages_that_were_not_delivered(tmp_path):
    store, mission, sessions = setup(tmp_path / "state.db")
    parent = agent_messages_tool(sessions, mission, "main")
    child = agent_messages_tool(sessions, mission, "a1")
    call(child, {"action": "send", "to": "main", "text": "First " + "A" * 2_000}, "large-1")
    call(child, {"action": "send", "to": "main", "text": "Second " + "B" * 2_000}, "large-2")

    page = call(parent, {"action": "inbox", "unread_only": True, "mark_read": True, "limit": 10, "max_chars": 512})
    assert len(page["items"]) == 1 and page["items"][0]["truncated"] is True
    unread = call(parent, {"action": "inbox", "unread_only": True, "limit": 10})
    assert len(unread["items"]) == 2
    assert all(item["read"] is False for item in unread["items"])
    store.close()
