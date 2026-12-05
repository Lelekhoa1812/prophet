"""Agent tool for a mission's durable Markdown context workspace."""
from __future__ import annotations

from prophet_agent.runtime.runner import Tool
from prophet_agent.runtime.context_workspace import ContextWorkspace

ALLOWED = {"action", "path", "scope", "query", "start_line", "end_line", "limit", "content", "description", "purpose", "text", "edits", "expected_version", "expected_hash", "context_chars", "cursor", "start_char"}


def context_files_tool(store, mission_id: str, scope: str, workspace: ContextWorkspace | None = None) -> Tool:
    """Create a context_files tool backed by the mission ledger."""
    if workspace is None:
        # Share the mission ledger so writes participate in its lease fence and purge lifecycle.
        workspace = ContextWorkspace(store)

    def run(args: dict, _key: str) -> dict:
        extra = sorted(set(args) - ALLOWED)
        if extra: raise ValueError(f"unknown arguments {extra}; allowed: {', '.join(sorted(ALLOWED))}")
        action = args.get("action", "list")
        if action not in {"list", "read", "search", "write", "append", "patch"}:
            raise ValueError("action must be list, read, search, write, append or patch")
        target_scope = args.get("scope", scope)
        if not isinstance(target_scope, str) or not target_scope.strip(): raise ValueError("scope must be non-empty text")
        if action in {"write", "append", "patch"} and target_scope not in (scope, "shared"):
            raise ValueError("you may write only to your own scope or the shared scope")
        if action == "list":
            list_scope = None if target_scope == "*" else target_scope
            return workspace.list_files(mission_id, list_scope, args.get("query", ""), int(args.get("limit", 100)), args.get("cursor"))
        if action == "search":
            search_scope = None if target_scope == "*" else target_scope
            return {"matches": workspace.search(mission_id, args.get("query"), search_scope,
                                                  int(args.get("limit", 30)), int(args.get("context_chars", 180)))}
        path = args.get("path")
        if not isinstance(path, str): raise ValueError("path is required")
        if action == "read":
            start = args.get("start_line", 1); end = args.get("end_line")
            return workspace.read(mission_id, path, target_scope, start, end, args.get("start_char", 0))
        if action == "write":
            return workspace.write(mission_id, target_scope, path, args.get("content"), args.get("description"), args.get("purpose"), args.get("expected_version"), args.get("expected_hash"), _key)
        if action == "append":
            return workspace.append(mission_id, target_scope, path, args.get("text"), args.get("expected_version"), args.get("expected_hash"), _key)
        return workspace.patch(mission_id, target_scope, path, args.get("edits"), args.get("expected_version"), args.get("expected_hash"), _key)

    return Tool("context_files", run, idempotent=True,
                doc="Durable mission Markdown workspace: list, read line ranges, search, write, append, or exact-text patch. Mutations require the current version; shared is writable by all mission agents.",
                title="Context files", activity="Updating context files")


CONTEXT_FILES_SPEC = {
    "name": "context_files", "title": "Context files", "activity": "Updating context files",
    "description": "Durable Markdown workspace for substantial notes, briefs, research and decisions. Use list/search to find files, read with line ranges, and make versioned edits.",
    "args": {"action": "list (default), read, search, write, append, patch", "path": "normalized relative .md path such as research/brief.md", "scope": "read one scope; use * for all-scope list/search; mutate own scope or shared (default: own)", "query": "list metadata filter or search text", "start_line/end_line/start_char": "bounded read cursor: inclusive line range (up to 200 lines), with character offset for very long lines", "limit/cursor": "paginated list/search result limit (1..500 list, 1..100 search) and list next_cursor", "content/description/purpose": "write a complete Markdown file and its index metadata", "text": "text to append", "edits": "patch list of {old,new}; every old text must match exactly once", "expected_version/expected_hash": "base read version and optional SHA-256; required for existing-file mutations"},
}
