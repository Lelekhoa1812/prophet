from concurrent.futures import ThreadPoolExecutor
import time

import pytest

from prophet_agent.runtime.agent_sessions import AgentSessions, SessionConflict
from prophet_agent.runtime.store import LeaseBound, LeaseLost, Store


def _setup(path):
    store = Store(path)
    mission = store.create_mission("goal", {})
    return store, mission, AgentSessions(store)


def test_session_survives_restart_with_checkpoint_partial_report_and_stable_id(tmp_path):
    path = tmp_path / "state.db"
    store, mission, sessions = _setup(path)
    a = sessions.create(mission, "a7", agent_type="researcher", brief="find evidence")
    assert sessions.create(mission, "a7", agent_type="researcher", brief="find evidence")["created"] == a["created"]
    sessions.transition(mission, "a7", "running")
    sessions.append(mission, "a7", "tool_result", {"tool": "search", "items": [1]}, idem_key="search-1")
    sessions.checkpoint(mission, "a7", {"step": 3}, memo="source pages remain")
    sessions.transition(mission, "a7", "checkpoint")
    sessions.append(mission, "a7", "partial_report", {"text": "Two dated findings; one question remains."})
    sessions.close(); store.close()

    reopened = AgentSessions(path)
    current = reopened.get(mission, "a7")
    assert current["status"] == "checkpoint"
    assert current["checkpoint"] == {"step": 3}
    assert current["memo"] == "source pages remain"
    page = reopened.transcript(mission, "a7")
    assert [e["kind"] for e in page["items"]][-1] == "partial_report"
    assert reopened.create(mission, "a7", agent_type="researcher", brief="find evidence")["agent_id"] == "a7"
    reopened.close()


def test_fanout_creation_and_message_delivery_are_idempotent(tmp_path):
    store, mission, sessions = _setup(tmp_path / "state.db")
    for name in ("a1", "a2"):
        sessions.create(mission, name, agent_type="general", brief="work")
    assert sessions.create(mission, "a1", agent_type="general", brief="work")["agent_id"] == "a1"
    with pytest.raises(SessionConflict):
        sessions.create(mission, "a1", agent_type="analyst", brief="different")
    sent = sessions.send(mission, "a1", "a2", {"text": "source found"}, idem_key="m-1")
    assert sessions.send(mission, "a1", "a2", {"text": "source found"}, idem_key="m-1")["seq"] == sent["seq"]
    assert sessions.inbox(mission, "a2", unread_only=True, mark_read=True)["items"][0]["body"] == {"text": "source found"}
    assert sessions.inbox(mission, "a2", unread_only=True)["items"] == []
    assert sessions.inbox(mission, "a2")["items"][0]["read"]
    with pytest.raises(SessionConflict):
        sessions.send(mission, "a1", "a2", {"text": "changed"}, idem_key="m-1")
    store.close()


def test_concurrent_transcript_appends_and_lifecycle_conflict(tmp_path):
    store, mission, sessions = _setup(tmp_path / "state.db")
    sessions.create(mission, "a1", agent_type="general", brief="work")
    sessions.transition(mission, "a1", "running")
    with ThreadPoolExecutor(max_workers=12) as pool:
        seqs = list(pool.map(lambda n: sessions.append(mission, "a1", "call", {"n": n}), range(400)))
    assert len(set(seqs)) == len(seqs)
    assert len(sessions.transcript(mission, "a1", limit=1000)["items"]) == 402  # created + status + calls
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _try_transition(sessions, mission), range(2)))
    assert results.count("completed") == 1 and results.count("conflict") == 1
    with pytest.raises(SessionConflict):
        sessions.transition(mission, "a1", "running")
    store.close()


def _try_transition(sessions, mission):
    try:
        sessions.transition(mission, "a1", "completed", expected="running")
        return "completed"
    except SessionConflict:
        return "conflict"


def test_1000_call_transcript_replay_uses_pages_and_caps_large_requests(tmp_path):
    store, mission, sessions = _setup(tmp_path / "state.db")
    sessions.create(mission, "a1", agent_type="general", brief="work")
    for i in range(1000):
        sessions.append(mission, "a1", "call", {"i": i}, idem_key=f"call-{i}")
    cursor, replayed = 0, []
    while True:
        page = sessions.transcript(mission, "a1", after_seq=cursor, limit=113)
        replayed.extend(page["items"])
        if page["next_cursor"] is None:
            break
        cursor = page["next_cursor"]
    assert len(replayed) == 1001  # creation event plus one per call
    assert [e["payload"].get("i") for e in replayed if e["kind"] == "call"] == list(range(1000))
    # Individual fetches are capped at PAGE_MAX; replay continues from the returned cursor.
    bounded = sessions.transcript(mission, "a1", limit=100_000)
    assert len(bounded["items"]) == 1000
    assert bounded["next_cursor"] is not None
    store.close()


def test_stale_lease_fences_every_mutation_and_leaves_connection_clean(tmp_path):
    store, mission, sessions = _setup(tmp_path / "state.db")
    sessions.create(mission, "a1", agent_type="general", brief="work")
    sessions.create(mission, "a2", agent_type="general", brief="work")
    sessions.transition(mission, "a1", "running")
    sessions.send(mission, "a1", "a2", {"note": "unread"}, idem_key="seed")
    store.acquire_lease(mission, "old-owner", 3600)
    store.conn.execute("UPDATE missions SET lease_owner='new-owner', lease_until=? WHERE id=?",
                       (time.time() + 3600, mission))
    stale = AgentSessions(LeaseBound(store, "old-owner"))
    mutations = [
        lambda: stale.create(mission, "a3", agent_type="general", brief="new"),
        lambda: stale.transition(mission, "a1", "completed"),
        lambda: stale.checkpoint(mission, "a1", {"step": 1}),
        lambda: stale.append(mission, "a1", "call", {"x": 1}),
        lambda: stale.send(mission, "a1", "a2", {"note": "new"}, idem_key="new-message"),
        lambda: stale.inbox(mission, "a2", mark_read=True),
    ]
    for mutate in mutations:
        with pytest.raises(LeaseLost):
            mutate()
        assert not store.conn.in_transaction
    store.close()


def test_transcript_idempotency_key_cannot_change_content(tmp_path):
    store, mission, sessions = _setup(tmp_path / "state.db")
    sessions.create(mission, "a1", agent_type="general", brief="work")
    first = sessions.append(mission, "a1", "call", {"x": 1}, idem_key="same")
    assert sessions.append(mission, "a1", "call", {"x": 1}, idem_key="same") == first
    with pytest.raises(SessionConflict):
        sessions.append(mission, "a1", "call", {"x": 2}, idem_key="same")
    store.close()


def test_partial_is_resumable_and_outcome_unknown_is_terminal(tmp_path):
    store, mission, sessions = _setup(tmp_path / "state.db")
    sessions.create(mission, "a1", agent_type="general", brief="work")
    sessions.transition(mission, "a1", "running")
    sessions.transition(mission, "a1", "partial")
    sessions.transition(mission, "a1", "running", expected="partial")
    sessions.transition(mission, "a1", "outcome_unknown")
    with pytest.raises(SessionConflict):
        sessions.transition(mission, "a1", "running")
    store.close()
