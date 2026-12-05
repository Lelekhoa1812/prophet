from concurrent.futures import ThreadPoolExecutor

import pytest

from prophet_agent.runtime.context_workspace import ContextWorkspace, StaleVersion
from prophet_agent.runtime.store import LeaseBound, LeaseLost, Store
from prophet_agent.tools.context_tool import context_files_tool


def test_persistence_versioned_patch_and_line_ranges(tmp_path):
    db = tmp_path / "context.sqlite"
    ws = ContextWorkspace(db)
    initial = ws.write("m", "main", "research/brief.md", "alpha\nbeta\ngamma\n", "Brief", "Decision record")
    assert initial["version"] == 1
    ws.close()
    ws = ContextWorkspace(db)
    read = ws.read("m", "research/brief.md", start_line=2, end_line=2)
    assert read["content"] == "beta\n" and read["start_line"] == 2 and read["end_line"] == 2
    patch = ws.patch("m", "main", "research/brief.md", [{"old": "beta", "new": "BETA"}, {"old": "gamma", "new": "GAMMA"}], 1, initial["sha256"])
    assert patch["version"] == 2
    assert ws.read("m", "research/brief.md")["content"] == "alpha\nBETA\nGAMMA\n"
    assert ws.search("m", "GAMMA")[0]["line"] == 3
    assert ws.list_files("m")["files"][0]["purpose"] == "Decision record"


def test_patch_requires_exactly_one_match_and_is_atomic(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "a.md", "same\nsame\n", "A", "test")
    with pytest.raises(ValueError, match="exactly once"):
        ws.patch("m", "main", "a.md", [{"old": "same", "new": "changed"}], 1)
    assert ws.read("m", "a.md")["version"] == 1


def test_stale_writers_concurrent_only_one_wins(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    initial = ws.write("m", "main", "a.md", "base", "A", "test")
    def update(s):
        try:
            return ws.write("m", "main", "a.md", s, "A", "test", 1, initial["sha256"])
        except StaleVersion:
            return "stale"
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(update, ["first", "second"]))
    assert sum(r == "stale" for r in results) == 1
    assert ws.read("m", "a.md")["version"] == 2


def test_large_file_search_and_patch(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    body = "\n".join(f"line {i}" for i in range(15000)) + "\nneedle at the end\n"
    created = ws.write("m", "main", "large.md", body, "Large", "Long record")
    hits = ws.search("m", "needle", limit=3)
    assert hits == [{"scope": "main", "path": "large.md", "line": 15001, "version": 1, "text": "needle at the end"}]
    updated = ws.patch("m", "main", "large.md", [{"old": "needle at the end", "new": "resolved at the end"}], 1, created["sha256"])
    assert updated["version"] == 2
    assert ws.read("m", "large.md", start_line=15001)["content"] == "resolved at the end\n"


def test_paths_scope_and_tool_authorization(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    with pytest.raises(ValueError): ws.write("m", "main", "../escape.md", "x", "X", "test")
    ws.write("m", "a1", "private.md", "private", "Private", "a1 findings")
    tool = context_files_tool(object(), "m", "main", ws)
    assert tool.fn({"action": "read", "scope": "a1", "path": "private.md"}, "k")["content"] == "private"
    assert tool.fn({"action": "list", "scope": "*"}, "k")["files"]
    with pytest.raises(ValueError, match="own scope or the shared scope"):
        tool.fn({"action": "write", "scope": "a1", "path": "private.md", "content": "bad", "description": "x", "purpose": "x", "expected_version": 1}, "k")
    shared = tool.fn({"action": "write", "scope": "shared", "path": "team.md", "content": "ok", "description": "Team", "purpose": "Shared brief"}, "k")
    assert shared["scope"] == "shared"
    assert tool.fn({"action": "search", "query": "private", "scope": "a1"}, "k")["matches"][0]["path"] == "private.md"


def test_large_read_is_bounded_and_cursor_handles_long_lines(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "huge.md", "x" * 50000 + "\nsecond\n", "Huge", "Long line")
    first = ws.read("m", "huge.md")
    assert len(first["content"]) == 20000 and first["truncated"]
    second = ws.read("m", "huge.md", start_line=first["next_line"], start_char=first["next_char"])
    assert len(second["content"]) == 20000 and second["next_char"] == 40000


def test_list_paginates_and_search_uses_index_across_scopes(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    for n in range(3): ws.write("m", "a1" if n == 2 else "main", f"d{n}.md", f"ordinary token{n}", f"Doc {n}", "metadata")
    page1 = ws.list_files("m", limit=2)
    page2 = ws.list_files("m", limit=2, cursor=page1["next_cursor"])
    assert len(page1["files"]) == 2 and len(page2["files"]) == 1 and page2["next_cursor"] is None
    assert ws.search("m", "token2", scope=None)[0]["scope"] == "a1"


def test_tool_retry_returns_saved_receipt_without_repeating_append(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "a.md", "base", "A", "test")
    tool = context_files_tool(object(), "m", "main", ws)
    args = {"action": "append", "path": "a.md", "text": " +", "expected_version": 1}
    first = tool.fn(args, "stable-key")
    retry = tool.fn(args, "stable-key")
    assert first == retry
    assert ws.read("m", "a.md")["content"] == "base +"
    with pytest.raises(ValueError, match="different context mutation"):
        tool.fn({**args, "text": "changed"}, "stable-key")


def test_failed_lease_fence_rolls_back_and_releases_caller(tmp_path):
    store = Store(tmp_path / "ledger.sqlite")
    mission = store.create_mission("goal", {})
    store.acquire_lease(mission, "owner", 60)
    wrong_owner = ContextWorkspace(LeaseBound(store, "stale-owner"))
    with pytest.raises(LeaseLost):
        wrong_owner.write(mission, "main", "a.md", "blocked", "A", "test")
    assert not store.conn.in_transaction
    assert store._caller is None
    # The shared store remains usable after the failed transaction/fence.
    ContextWorkspace(store).write(mission, "main", "a.md", "allowed", "A", "test")
    assert store.conn.execute("SELECT content FROM context_files WHERE mission_id=?", (mission,)).fetchone()[0] == "allowed"
    store.close()


def test_search_uses_literal_substrings_and_bounds_metadata(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "terms.md", "A needle contains eel and NEE; Straße\n", "Terms", "Substring checks")
    assert ws.search("m", "eel")[0]["line"] == 1
    assert ws.search("m", "NEE")[0]["text"].startswith("A needle")
    assert ws.search("m", "STRASSE")[0]["line"] == 1
    with pytest.raises(ValueError, match="at most 500"):
        ws.write("m", "main", "too-much.md", "x", "d" * 501, "p")
    for n in range(50):
        ws.write("m", "main", f"doc-{n:02}.md", "x", "d" * 500, "p" * 500)
    page = ws.list_files("m", limit=100)
    assert len(str(page)) <= ws.MAX_RESULT_CHARS + 100
    assert page["next_cursor"] is not None
