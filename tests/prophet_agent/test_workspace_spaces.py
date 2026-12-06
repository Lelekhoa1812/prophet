"""Mission 16, FEAT 3: workspace spaces, history, delete/move, grep/glob, fuzzy patches, templates and the live index."""
import pytest

from prophet_agent.runtime.context_workspace import ContextWorkspace, StaleVersion, purge_space, space_key
from prophet_agent.runtime.goal import _live_context, _plan_messages
from prophet_agent.tools.context_tool import context_files_tool


def _tool(ws, mission="m1", scope="main", nb="nb1"):
    t = context_files_tool(None, mission, scope, workspace=ws, notebook_id=nb)
    calls = iter(range(10**6))
    return lambda **a: t.fn(a, f"k-{mission}-{scope}-{next(calls)}"), t


def test_notebook_space_carries_to_later_missions_and_project_to_every_notebook(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    first, _ = _tool(ws, "m1", nb="nb1")
    first(action="write", space="notebook", path="findings/rate.md", content="cash rate 4.85 from RBA table",
          description="Cash rate level", purpose="current level")
    first(action="write", space="project", path="runbook/fetch.md", content="use official_series rba", description="RBA fetch",
          purpose="commands that work")
    first(action="write", path="scratch.md", content="mission only", description="scratch", purpose="temp")
    later, _ = _tool(ws, "m2", nb="nb1")
    assert later(action="read", space="notebook", path="findings/rate.md")["content"].startswith("cash rate")
    assert later(action="list")["files"] == []                      # mission space is per mission
    other, _ = _tool(ws, "m3", nb="nb2")
    assert other(action="list", space="notebook")["files"] == []    # another notebook does not see it
    assert other(action="read", space="project", path="runbook/fetch.md")["version"] == 1


def test_persistent_spaces_write_only_shared_and_need_a_notebook(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    call, _ = _tool(ws, scope="a1")
    with pytest.raises(ValueError, match="writes scope shared"):
        call(action="write", space="project", scope="a1", path="x.md", content="x", description="d", purpose="p")
    none, _ = _tool(ws, nb="")
    t = context_files_tool(None, "m9", "main", workspace=ws, notebook_id="")
    with pytest.raises(ValueError, match="no notebook"):
        t.fn({"action": "list", "space": "notebook"}, "k")
    assert space_key("project", "m") == "project"


def test_delete_history_and_revert_keep_version_numbers_rising(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    v1 = ws.write("m", "main", "plans/p.md", "one\n", "Plan", "plan")
    v2 = ws.write("m", "main", "plans/p.md", "two\n", "Plan", "plan", 1)
    ws.delete("m", "main", "plans/p.md", 2)
    with pytest.raises(ValueError, match="no workspace file"):
        ws.read("m", "plans/p.md")
    hist = ws.history("m", "main", "plans/p.md")
    assert [v["version"] for v in hist["versions"]] == [2, 1] and hist["current_version"] is None
    assert ws.read_version("m", "main", "plans/p.md", 1)["content"] == "one\n"
    back = ws.revert("m", "main", "plans/p.md", 1, None)
    assert back["version"] == 3 and ws.read("m", "plans/p.md")["content"] == "one\n"
    assert v1["version"] == 1 and v2["version"] == 2


def test_move_requires_free_target_and_carries_content(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "a.md", "alpha", "A", "a")
    ws.write("m", "main", "b.md", "beta", "B", "b")
    with pytest.raises(ValueError, match="already exists"):
        ws.move("m", "main", "a.md", "b.md", 1)
    moved = ws.move("m", "main", "a.md", "research/a.md", 1)
    assert moved["version"] == 2 and ws.read("m", "research/a.md")["content"] == "alpha"
    assert ws.grep("m", "alpha")["matches"][0]["path"] == "research/a.md"
    with pytest.raises(StaleVersion):
        ws.move("m", "main", "research/a.md", "c.md", 1)


def test_grep_regex_glob_context_and_output_modes(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "findings/gold.md", "intro\nGold 4,169 USD/oz\nend\n", "Gold", "level")
    ws.write("m", "main", "findings/spx.md", "S&P 6,950 points\n", "SPX", "level")
    ws.write("m", "main", "plans/p.md", "check gold later\n", "Plan", "plan")
    hits = ws.grep("m", r"\d,\d{3}", regex=True)["matches"]
    assert {h["path"] for h in hits} == {"findings/gold.md", "findings/spx.md"}
    only = ws.grep("m", "gold", glob="findings/*.md", context_lines=1)["matches"]
    assert len(only) == 1 and only[0]["text"] == "intro\nGold 4,169 USD/oz\nend"
    assert ws.grep("m", "gold", case_sensitive=True)["matches"] == [] or all(
        "gold" in h["text"] for h in ws.grep("m", "gold", case_sensitive=True)["matches"])
    assert ws.grep("m", "gold", output="files")["total"] == 2
    assert ws.grep("m", "o", output="count")["total_files"] == 3
    with pytest.raises(ValueError, match="regular expression"):
        ws.grep("m", "(", regex=True)
    assert [f["path"] for f in ws.glob("m", "findings/**")["files"]] and ws.glob("m", "plans/*.md")["total"] == 1


def test_patch_falls_back_to_normalised_lines_and_names_closest_lines(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("m", "main", "d.md", "Status: proposed   \nThe bank’s rate held.\nEnd\n", "D", "d")
    r = ws.patch("m", "main", "d.md", [{"old": "Status: proposed", "new": "Status: accepted"}], 1)
    assert ws.read("m", "d.md")["content"].startswith("Status: accepted   \n") and r["matched"] == ["exact"]
    r = ws.patch("m", "main", "d.md", [{"old": "The bank's rate held.", "new": "The bank's rate rose."}], 2)
    assert "punctuation" in r["matched"][0] and "rose" in ws.read("m", "d.md")["content"]
    with pytest.raises(ValueError, match="closest lines"):
        ws.patch("m", "main", "d.md", [{"old": "The banks rate fell sharply", "new": "x"}], 3)
    assert ws.read("m", "d.md")["version"] == 3                       # nothing written on a miss
    ws.write("m", "main", "e.md", "x x x", "E", "e")
    assert ws.patch("m", "main", "e.md", [{"old": "x", "new": "y", "replace_all": True}], 1)["matched"] == ["exact x3"]


def test_doc_type_puts_files_in_folders_and_starts_from_template(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    made = ws.write("m", "main", "decisions/use-rba-table.md", None, "ADR", "decision", doc_type="decision")
    text = ws.read("m", "decisions/use-rba-table.md")["content"]
    assert made["version"] == 1 and text.startswith("# Use rba table") and "## Decision" in text
    with pytest.raises(ValueError, match="belongs under decisions/"):
        ws.write("m", "main", "notes/x.md", None, "ADR", "decision", doc_type="decision")


def test_manifest_is_bounded_and_leads_with_the_index_file(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("project", "shared", "MEMORY.md", "\n".join(f"- point {i}" for i in range(100)), "Index", "index")
    for i in range(80):
        ws.write("project", "shared", f"findings/f{i}.md", "x", f"finding number {i}", "f")
    text = ws.manifest([("project", "project")], max_chars=1500, index_lines=10)
    assert len(text) <= 1500 and "MEMORY.md (first 10 lines)" in text and "- point 9" in text and "- point 10" not in text
    assert "more; use context_files" in text


def test_live_index_reaches_the_planner_prompt(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    call, tool = _tool(ws)
    call(action="write", space="notebook", path="MEMORY.md", content="- cash rate source: RBA F1", description="index",
         purpose="index")
    assert "cash rate source: RBA F1" in _live_context({"context_files": tool})
    from prophet_agent.runtime.goal import Memo
    msgs = _plan_messages("goal", {"context_files": tool}, [], Memo())
    assert "Workspace files" in msgs[1]["content"] and "RBA F1" in msgs[1]["content"]


def test_purge_space_removes_one_notebook_only(tmp_path):
    ws = ContextWorkspace(tmp_path / "c.sqlite")
    ws.write("nb:a", "shared", "x.md", "a", "A", "a")
    ws.write("nb:b", "shared", "x.md", "b", "B", "b")
    ws.write("nb:a", "shared", "x.md", "a2", "A", "a", 1)
    with ws.lock:
        purge_space(ws.conn, "nb:a")
    assert ws.list_files("nb:a")["files"] == [] and ws.history("nb:a", "shared", "x.md")["versions"] == []
    assert ws.read("nb:b", "x.md", scope="shared")["content"] == "b"
