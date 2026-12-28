"""Explicit capability snapshots and on-demand tool-contract discovery.

Loading is deterministic and does not execute a tool with invented arguments. The
snapshot belongs to the mission, so resumption uses the instructions it started with.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from prophet_agent import mentions
from prophet_agent.runtime.runner import Tool
from prophet_agent.skills import canonical, list_skills, read_skill


def expand_selections(text: str, tools: dict[str, Tool]) -> str:
    """Typed catalogue commands carry the same structure as picker selections.

    Existing mentions, code examples and URL/path segments are left intact. Agent-only
    entries are deliberately absent from this user-facing command index.
    """
    from prophet_agent.catalogue import skill_catalogue, tool_catalogue, validate_catalogue

    skill_rows = list_skills()
    validate_catalogue(skill_rows, tools.values())
    aliases = {}
    for kind, rows in (("skill", skill_catalogue(skill_rows)), ("tool", tool_catalogue(tools.values()))):
        for row in rows:
            if row["visibility"] == "user":
                aliases[row["command"]] = (kind, row["name"])
    slash = re.compile(r"(?<![\w:/])/(?P<name>[a-z][a-z0-9]*(?:_[a-z0-9]+){0,2})(?![\w/])")
    protected = re.compile(r"```[\s\S]*?(?:```|$)|`[^`\n]*`|" + mentions.LINK.pattern)

    def resolve(part: str) -> str:
        def replace(match):
            alias = match.group("name")
            if alias not in aliases:
                return match.group(0)
            kind, name = aliases[alias]
            return mentions.link(kind, name, "/" + alias)
        return slash.sub(replace, part)

    out, start = [], 0
    for match in protected.finditer(text):
        out.extend((resolve(text[start:match.start()]), match.group(0)))
        start = match.end()
    return "".join(out) + resolve(text[start:])


def selected_capabilities(text: str, tools: dict[str, Tool]) -> list[dict[str, Any]]:
    """Resolve every explicit selection, refusing stale or unavailable capabilities."""
    from prophet_agent.catalogue import skill_catalogue, tool_catalogue

    skills = {s["name"]: s for s in skill_catalogue(list_skills())}
    tool_rows = {t["name"]: t for t in tool_catalogue(tools.values())}
    selected = []
    for pick in mentions.parse(text):
        if pick.kind == "file":
            continue
        name = (canonical(pick.id) or pick.id) if pick.kind == "skill" else pick.id     # an old skill id still selects it
        row = (skills if pick.kind == "skill" else tool_rows).get(name)
        if row is None:
            raise ValueError(f"selected {pick.kind} {pick.id!r} is unavailable; remove it or select it again")
        body = read_skill(name) if pick.kind == "skill" else tools[name].doc
        selected.append({"kind": pick.kind, "name": name, "title": row["title"],
                         "command": row["command"], "group": row["group"], "body": body,
                         "sha256": hashlib.sha256(body.encode()).hexdigest()})
    return selected


def selection_context(selected: list[dict]) -> str:
    parts = []
    for item in selected:
        if item["kind"] == "skill":
            parts.append(f'The person invoked the playbook "{item["title"]}" (/{item["command"]}). '
                         f'Follow it for this task:\n{item["body"]}')
        else:
            parts.append(f'The person asked for these tools by name: {item["title"]} (tool {item["name"]}). '
                         'Its full contract is loaded below. Invoke it using arguments established from the request '
                         'or evidence. A load is not execution. If inputs are unavailable, establish them first.\n'
                         + item["body"])
    return "\n\n".join(parts)


def pending_tools(selected: list[dict], history: list[dict]) -> list[str]:
    """Selections are fulfilled by successful execution, including delegated evidence."""
    used = set()
    stack = list(history)
    while stack:
        item = stack.pop()
        if item.get("kind") == "subagent":
            stack.extend(item.get("evidence") or [])
        if item.get("kind") == "tool" and "result" in item and not item.get("error") and not item.get("rejected"):
            used.add(item.get("tool"))
    return [item["name"] for item in selected if item["kind"] == "tool" and item["name"] not in used]


def load_tools_tool(tools: dict[str, Tool]) -> Tool:
    from prophet_agent.catalogue import tool_catalogue

    rows = tool_catalogue(tools.values())

    def load(args: dict, _key: str) -> dict:
        if set(args) - {"names", "group", "query", "offset", "limit"}:
            raise ValueError("allowed arguments: names, group, query, offset, limit")
        names = args.get("names")
        if names is not None and (not isinstance(names, list) or not names or any(not isinstance(n, str) for n in names)):
            raise ValueError("names must be a non-empty list of tool names")
        missing = None
        if names and any(n not in tools for n in names):
            import difflib
            bad = [n for n in names if n not in tools]
            hints = {n: difflib.get_close_matches(n, list(tools), n=2, cutoff=0.6) for n in bad}
            said = "; ".join(f"{n} (did you mean {', '.join(h)}?)" if h else n for n, h in hints.items())
            missing = f"unknown tool {said}. This agent's tools: {', '.join(sorted(tools))}"
            names = [n for n in names if n in tools]
            if not names:
                raise ValueError(missing)
        query = args.get("query", "")
        group = args.get("group")
        if query is None:
            query = ""
        if not isinstance(query, str) or (group is not None and not isinstance(group, str)):
            raise ValueError("query and group must be text")
        offset = 0 if args.get("offset") is None else args.get("offset", 0)
        limit = 10 if args.get("limit") is None else args.get("limit", 10)
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 30:
            raise ValueError("offset must be nonnegative; limit must be 1..30")
        matches = [row for row in rows if (not names or row["name"] in names)
                   and (group is None or row["group"] == group)
                   and (not query or query.casefold() in (row["name"] + row["title"] + row["summary"]).casefold())]
        page = matches[offset:offset + limit]
        return {**({"not_loaded": missing} if missing else {}), "tools": [{"name": r["name"], "group": r["group"], "contract": tools[r["name"]].doc} for r in page],
                "total": len(matches), "next_offset": offset + len(page) if offset + len(page) < len(matches) else None}

    return Tool("load_tools", load, idempotent=True, title="Load tools", activity="Loading tool contracts",
                doc="load_tools(names?: list of exact tool names, group?: usage group, query?: text, offset?: 0, "
                    "limit?: 1..30): load full contracts before use. Discovery includes only this agent's permitted tools.")


FULL_BUDGET = 25_000     # characters of full contracts below which nothing is deferred (every sub-agent role fits; the lead does not)
DEFERRED_BUDGET = 3500   # characters of one-line deferred entries before the listing falls back to names by group


def tool_lines(tools: dict[str, Tool], history: list[dict]) -> str:
    """Short grouped discovery entries; only active contracts occupy full prompt space.

    Mission 17 (audit): every deferred tool printed a 180-character cut of its doc, mid-word, on every step, so the listing
    grew with the catalogue. Now a deferred entry is its first complete sentence (at most 120 characters), and when those
    entries pass DEFERRED_BUDGET the deferred tools are listed by name within their group, with load_tools(query=...) to
    search them, as Claude Code defers tools behind a search once they exceed a share of the context."""
    from prophet_agent.catalogue import one_line, tool_catalogue

    active = {"load_tools", "notes", "analyst_skill", "read_observation", "context_files", "agent_messages", "driver_map"}
    for obs in history:
        if obs.get("kind") == "tool":
            active.add(obs.get("tool"))
            if obs.get("tool") == "load_tools":
                active.update(row["name"] for row in (obs.get("result") or {}).get("tools", []))
    rows = sorted(tool_catalogue(tools.values()), key=lambda r: (r["group"], r["name"]))
    if sum(len(tools[r["name"]].doc or "") for r in rows) <= FULL_BUDGET:
        # Missions FOURDAY and SOCIALBAN (2026-12-22): each researcher spent the first of its 20 steps loading contracts for
        # the few tools its role has.
        active = {r["name"] for r in rows}
    deferred = {r["name"]: one_line(r["summary"] or tools[r["name"]].doc or "") for r in rows if r["name"] not in active}
    compact = sum(len(n) + len(d) + 4 for n, d in deferred.items()) > DEFERRED_BUDGET
    if deferred:
        lines = ["load_tools remains a route for a deferred tool's complete arguments"
                 + (" (names only below; load_tools with query= finds a tool by what it does)." if compact else ".")]
    else:
        lines = ["Every tool is listed with its complete arguments: call it directly, there is nothing to load."]
    group = None
    for row in rows:
        if row["group"] != group:
            group = row["group"]
            names = [r["name"] for r in rows if r["group"] == group and r["name"] in deferred]
            lines.append(f"{group}:" + (f" deferred: {', '.join(names)}" if compact and names else ""))
        if row["name"] in active:
            lines.append(f'- {row["name"]}: {tools[row["name"]].doc}')
        elif not compact:
            lines.append(f'- {row["name"]}: {deferred[row["name"]]} [deferred contract]')
    return "\n".join(lines)
