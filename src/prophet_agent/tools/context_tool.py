"""Agent tool for the durable Markdown workspace: mission, notebook and project spaces.

Motivation vs Logic
Motivation (Mission 16, FEAT 3): agents need to keep research, findings, decisions, plans, missions, learnings and the commands
and files that matter, edit them in small patches instead of rewriting, find them again with grep, and still know they exist
after compaction, in a sub-agent, or in the next session. Before this, files lived for one mission and the planner never saw an
index of them.
Logic: ``space`` picks where a file lives (``mission``: this mission's agents; ``notebook``: later turns of the same notebook;
``project``: every session). In mission space each agent writes its own scope or ``shared``; in notebook and project space every
agent writes ``shared``. All mutations are versioned, idempotent per tool call and fenced by the calling mission. The tool's
``context`` callable renders the bounded index the planner sees every turn.
"""
from __future__ import annotations

from typing import Any

from prophet_agent.runtime.context_workspace import DOC_TYPES, INDEX_FILE, ContextWorkspace, space_key
from prophet_agent.runtime.runner import Tool

ACTIONS = ("list", "read", "search", "grep", "glob", "write", "append", "patch", "delete", "move", "history", "read_version",
           "revert", "templates")
MUTATIONS = {"write", "append", "patch", "delete", "move", "revert"}
ALLOWED = {"action", "space", "path", "new_path", "scope", "query", "pattern", "regex", "case_sensitive", "glob", "context_lines",
           "output", "start_line", "end_line", "limit", "content", "description", "purpose", "doc_type", "text", "edits",
           "expected_version", "expected_hash", "version", "context_chars", "cursor", "start_char"}
SPACES = ("mission", "notebook", "project")


def _flag(args: dict, name: str) -> bool:
    """A true/false argument. Text such as "false" is refused rather than read as true (bool("false") is True)."""
    v = args.get(name, False)
    if type(v) is not bool:
        raise ValueError(f"{name} must be true or false, not {v!r}")
    return v


def mission_notebook(store: Any, mission_id: str) -> str | None:
    """The notebook a mission belongs to; a side mission takes its root mission's notebook."""
    db = getattr(store, "_store", store)
    try:
        with db.lock:
            row = db.conn.execute("SELECT notebook_id FROM missions WHERE id=?", (mission_id,)).fetchone()
            if row is not None and row[0]:
                return row[0]
            side = db.conn.execute("SELECT m.notebook_id FROM side_missions s JOIN missions m ON m.id=s.root_mission_id "
                                   "WHERE s.side_mission_id=?", (mission_id,)).fetchone()
    except Exception:  # noqa: BLE001 - a store without the side table has no notebook link
        return None
    return side[0] if side is not None and side[0] else None


def context_files_tool(store, mission_id: str, scope: str, workspace: ContextWorkspace | None = None,
                       notebook_id: str | None = None) -> Tool:
    """Create a context_files tool backed by the mission ledger."""
    if workspace is None:
        # Share the mission ledger so writes participate in its lease fence and purge lifecycle.
        workspace = ContextWorkspace(store)
    nb = notebook_id if notebook_id is not None else mission_notebook(store, mission_id)

    def spaces() -> list[tuple[str, str]]:
        out = [(mission_id, "mission")]
        if nb:
            out.append((f"nb:{nb}", "notebook"))
        out.append(("project", "project"))
        return out

    def run(args: dict, _key: str) -> dict:
        args = dict(args)
        # Live AURATE 10e4fec9 (2026-12-25): carry is a sandbox field and does not change a workspace read.
        args.pop("carry", None)
        extra = sorted(set(args) - ALLOWED)
        if extra:
            raise ValueError(f"unknown arguments {extra}; allowed: {', '.join(sorted(ALLOWED))}")
        action = args.get("action", "list")
        if action not in ACTIONS:
            raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
        if action == "templates":
            return {"doc_types": {k: {"folder": v[0], "template": v[1]} for k, v in DOC_TYPES.items()},
                    "index_file": INDEX_FILE, "spaces": list(SPACES)}
        kind = args.get("space", "mission")
        # Live AURATE 251c7e4e and panel AURATE 07799be4: space "shared" is the mission shared scope, not a space name.
        if kind == "shared":
            kind = "mission"
            args.setdefault("scope", "shared")
        key = space_key(kind, mission_id, nb)
        persistent = kind != "mission"
        default_scope = "shared" if persistent else scope
        target_scope = args.get("scope", default_scope)
        if not isinstance(target_scope, str) or not target_scope.strip():
            raise ValueError("scope must be non-empty text")
        if action in MUTATIONS:
            if persistent and target_scope != "shared":
                raise ValueError(f"in the {kind} space every agent writes scope shared")
            if not persistent and target_scope not in (scope, "shared"):
                raise ValueError("you may write only to your own scope or the shared scope")
        any_scope = None if target_scope == "*" else target_scope
        if action == "list":
            return workspace.list_files(key, any_scope, args.get("query", ""), int(args.get("limit", 100)), args.get("cursor"))
        if action == "search":
            return {"matches": workspace.search(key, args.get("query"), any_scope, int(args.get("limit", 30)),
                                                  int(args.get("context_chars", 180)))}
        if action == "grep":
            return workspace.grep(key, args.get("pattern") or args.get("query"), any_scope, regex=_flag(args, "regex"),
                                  case_sensitive=_flag(args, "case_sensitive"), glob=args.get("glob"),
                                  context_lines=int(args.get("context_lines", 0)), output=args.get("output", "content"),
                                  limit=int(args.get("limit", 50)))
        if action == "glob":
            return workspace.glob(key, args.get("pattern") or args.get("glob") or "", any_scope, int(args.get("limit", 200)))
        path = args.get("path")
        if not isinstance(path, str):
            raise ValueError("path is required")
        fence = mission_id
        if action == "read":
            return workspace.read(key, path, target_scope, args.get("start_line", 1), args.get("end_line"), args.get("start_char", 0))
        if action == "history":
            return workspace.history(key, target_scope, path, int(args.get("limit", 20)))
        if action == "read_version":
            return workspace.read_version(key, target_scope, path, int(args.get("version")))
        if action == "write":
            description, purpose = args.get("description"), args.get("purpose")
            # Live SPX 57eb17a1 (2026-12-28): a write with content and a path was refused for missing description and purpose.
            stem = path.rsplit("/", 1)[-1] if isinstance(path, str) else "note"
            if not isinstance(description, str) or not description.strip():
                description = stem
            if not isinstance(purpose, str) or not purpose.strip():
                purpose = f"notes stored at {path}" if isinstance(path, str) else "mission notes"
            return workspace.write(key, target_scope, path, args.get("content"), description, purpose,
                                   args.get("expected_version"), args.get("expected_hash"), _key, fence=fence,
                                   doc_type=args.get("doc_type"))
        if action == "append":
            return workspace.append(key, target_scope, path, args.get("text"), args.get("expected_version"),
                                    args.get("expected_hash"), _key, fence=fence)
        if action == "patch":
            return workspace.patch(key, target_scope, path, args.get("edits"), args.get("expected_version"),
                                   args.get("expected_hash"), _key, fence=fence)
        if action == "delete":
            return workspace.delete(key, target_scope, path, args.get("expected_version"), args.get("expected_hash"), _key, fence=fence)
        if action == "move":
            return workspace.move(key, target_scope, path, args.get("new_path"), args.get("expected_version"),
                                  args.get("expected_hash"), _key, fence=fence)
        return workspace.revert(key, target_scope, path, int(args.get("version")), args.get("expected_version"), _key, fence=fence)

    def index() -> str:
        text = workspace.manifest(spaces())
        if not text:
            return ""
        return ("Workspace files (rebuilt each turn; read before you rely on a file, and keep MEMORY.md as the short index "
                "of what matters):\n" + text)

    return Tool("context_files", run, idempotent=True, doc=spec_doc_line(), title="Context files",
                activity="Updating context files", context=index)


def spec_doc_line() -> str:
    return ("Durable Markdown workspace in three spaces (mission, notebook, project): list, glob, grep (literal or regex, path "
            "glob, context lines), read line ranges, write (optionally from a doc_type template), append, patch with {old,new} "
            "edits, delete, move, history, read_version, revert. Mutations need the current version.")


CONTEXT_FILES_SPEC = {
    "name": "context_files", "title": "Context files", "activity": "Updating context files",
    "description": ("Durable Markdown workspace for research, findings, decisions (ADRs), plans, missions, learnings and a runbook "
                    "of commands and files that work. space=mission is this mission's agents; notebook carries into later turns "
                    "of this notebook; project carries into every session. Keep MEMORY.md (shared scope) as the short index of "
                    "what matters: it is shown to you every turn, with the file list. Find files with glob/grep, read ranges, "
                    "and change them with small patches rather than rewriting."),
    "args": {"action": "list (default), glob, grep, search, read, write, append, patch, delete, move, history, read_version, "
                       "revert, templates",
             "space": "mission (default), notebook or project",
             "path": "relative .md path such as findings/cash-rate-level.md; MEMORY.md is the index file",
             "scope": "read one scope (* for all); in mission space write your own scope or shared, elsewhere shared",
             "pattern/regex/case_sensitive/glob/context_lines/output": "grep: literal text unless regex=true; glob limits paths "
                                                                     "(e.g. findings/*.md); output content, files or count",
             "start_line/end_line/start_char": "bounded read: up to 200 lines per call, with next_line to continue",
             "content/description/purpose/doc_type": "write a whole file and its index metadata; doc_type (research, finding, "
                                                      "decision, plan, mission, learning, runbook) puts it in its folder and "
                                                      "starts it from the template when content is empty",
             "text": "append text",
             "edits": "patch: list of {old,new,replace_all?}; old must match once, exactly or as whole lines ignoring "
                      "whitespace/punctuation; a miss names the closest lines",
             "new_path": "move target", "version": "history version for read_version or revert",
             "expected_version/expected_hash": "the version you read; required to change an existing file",
             "limit/cursor": "page size (list 1..100, grep 1..200, glob 1..500) and list next_cursor"},
}
