"""Explicit leading chat commands for agent orchestration and side questions."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Command:
    kind: str
    task: str


_PREFIX = re.compile(r"^/(agents|btw)(?=$|\s)(?:\s+)?", re.IGNORECASE)
_PLAIN = re.compile(r"^(agents|btw):(?=$|\s)(?:\s+)?", re.IGNORECASE)
_KINDS = {"agents", "btw"}


def parse_command(value: str | dict[str, Any] | None) -> Command | None:
    """Parse only an explicit leading command, its ``agents:``/``btw:`` alias, or a structured command object.

    Bare commands are returned with an empty task so a client can show the agent manager; ``mission_brief`` raises the
    clear input-required error if it tries to start work from one.
    """
    if isinstance(value, dict):
        if value.get("type") != "prophet:command":
            return None
        kind = str(value.get("command") or value.get("kind") or "").strip().lower()
        if kind.startswith("/"):
            kind = kind[1:]
        if kind not in _KINDS:
            raise ValueError("command must be agents or btw")
        task = value.get("task", value.get("text", ""))
        if not isinstance(task, str):
            raise ValueError("command task must be text")
        return Command(kind, task.strip())
    if not isinstance(value, str):
        return None
    text = value.lstrip()
    # Do not reinterpret a code sample or quoted code as an executable chat command.
    if text.startswith(("`", "~~~", "```")):
        return None
    match = _PREFIX.match(text) or _PLAIN.match(text)
    if not match:
        return None
    return Command(match.group(1).lower(), text[match.end():].strip())


def mission_brief(cmd: Command) -> str:
    """Build the durable mission brief without adding a subject or deliverable the user did not request."""
    if not isinstance(cmd, Command):
        raise TypeError("cmd must be a Command")
    if not cmd.task.strip():
        raise ValueError(f"Input required: add a task after /{cmd.kind}.")
    if cmd.kind == "agents":
        return (
            "Mission kind: coordinated multi-agent work.\n"
            f"User request (verbatim): {cmd.task.strip()}\n\n"
            "Objective: complete the user's request by assigning distinct parts to agents, then combine their findings "
            "into one response that answers the request. Preserve the request's stated scope and constraints; do not "
            "invent additional goals.\n\n"
            "Plan: the first action must be delegate or lanes, with at least two agents and distinct, non-overlapping "
            "tasks that together address the request. Make each brief self-contained and state what evidence or result "
            "that agent should return. When the requested work has more tasks than fit in one fan-out, coordinate the "
            "work in batches. Use agent_messages to discover agents, share findings, ask focused questions, and report "
            "back to main. Continue useful work while waiting for replies.\n\n"
            "Deliverable: one integrated response to the user. State what the agents established, include the relevant "
            "evidence, and identify any part of the request they could not complete.\n\n"
            "Constraints: the user request above is the full scope. Do not claim a result without supporting evidence."
        )
    if cmd.kind == "btw":
        return (
            "Handle this side request directly and keep it separate from any other mission work.\n"
            f"User's request (verbatim): {cmd.task.strip()}\n\n"
            "Answer the request as written. Do not expand its scope; state any uncertainty plainly."
        )
    raise ValueError(f"unknown command kind {cmd.kind!r}")


def validate_orchestration_plan(plan: Any) -> str | None:
    """Return a refusal reason unless the first orchestration plan fans out to distinct tasks.

    ``None`` means acceptable. Batching larger workloads is left to the caller; each plan's target array still uses the
    normal action schema's own size limit.
    """
    if not isinstance(plan, dict):
        return "An /agents mission must begin with an orchestration plan."
    action = plan.get("action")
    if action not in ("delegate", "lanes"):
        return "An /agents mission must start with delegate or lanes before any other work."
    key = "tasks" if action == "delegate" else "lanes"
    targets = plan.get(key)
    if not isinstance(targets, list):
        # A single target in the top-level fields is legal for ordinary delegation but cannot satisfy /agents fan-out.
        return "An /agents mission needs at least two distinct agent tasks in its first plan."
    tasks = []
    for target in targets:
        if not isinstance(target, dict) or not isinstance(target.get("task"), str) or not target["task"].strip():
            return "Every /agents target needs a non-empty task."
        tasks.append(" ".join(target["task"].split()).casefold())
    if len(tasks) < 2:
        return "An /agents mission needs at least two distinct agent tasks in its first plan."
    if len(set(tasks)) != len(tasks):
        return "The first /agents plan must give each agent a distinct task."
    return None
