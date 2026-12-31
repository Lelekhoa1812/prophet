"""Mission runner: replays a deterministic program against the ledger, so a crash resumes without repeating work.

Motivation vs Logic
Motivation: an agent program calls the model and tools many times. If the process dies, the next run must continue
from the last finished step, must not re-run a tool that already succeeded, and must not guess at a tool whose outcome
was never recorded.
Logic: the program is ordinary Python that calls ``ctx.step(name, fn)`` and ``ctx.call(tool, args)``. Steps are
numbered by call order, so a replay reaches the same numbers. A finished step returns its stored value without running
``fn``. A tool call is keyed by (mission, step, tool, args); a recorded result is returned as is. A call left in
"started" is re-run only if the tool is declared idempotent, and then it receives the same key so the external system
can deduplicate. Otherwise the mission stops with ``outcome_unknown`` for a human to decide. ``ctx.ask`` records an
open question and raises ``Paused``; answering it resolves the call, and the next run continues past it.

Crashes are simulated with a BaseException subclass so that the runner's cleanup does not run, which matches a real
kill: the lease and the status stay as they were, and a later runtime must wait for the lease to expire.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from prophet_agent.nim.errors import TOOL_ERROR_CHARS, redact

from .store import LeaseBound, LeaseHeld, LeaseLost, OutcomeUnknown, Store, idem_key, is_busy


class Paused(Exception):
    """The program is waiting for the user to answer a question."""

    def __init__(self, question_id: str):
        super().__init__("waiting for user answer")
        self.question_id = question_id


# Calls that do no work on the data are not charged to a call budget: reads of playbooks and notes, and a read of a stored
# observation (round 3, A5-02). ``ask_user`` is not a tool call either: the question is the cost, the answer is free.
READ_ONLY = ("analyst_skill", "notes", "read_observation", "load_tools", "context_files", "agent_messages")
UNCHARGED = READ_ONLY + ("ask_user",)
# Mission-wide cap on calls made by delegated sub-agents (round 3, A5-01): a safety stop, not the lead's allowance. It is
# the largest type's step budget (14) times 24 sub-agents. There is no cap on how many a mission starts (owner, 1 January 2027).
DELEGATED_CALLS = 14 * 24


class Cancelled(Exception):
    """The person asked this mission to stop."""


class ArgumentRejected(Exception):
    """A tool refused its arguments before doing any work (round 3, A5-12). The call is recorded as "rejected": it is not
    charged to a budget, and the same refusal is returned on a replay without running the tool again."""


# The refusals the tools raise today, matched by their wording: "unknown arguments ...; allowed: ...", "x must be one of
# [...]". Tools should raise ArgumentRejected directly; until they do, the wording is the signal.
_ARG_REFUSAL = re.compile(r"unknown arguments|must be one of|allowed: |use these names|is required|missing required", re.I)


def is_argument_refusal(exc: BaseException) -> bool:
    return isinstance(exc, (ValueError, TypeError, ArgumentRejected)) and bool(_ARG_REFUSAL.search(str(exc)))


class BudgetExceeded(Exception):
    def __init__(self, which: str, detail: str | None = None):
        super().__init__(f"budget exhausted: {which}")
        self.which = which
        self.detail = detail      # what stopped the part, in words (a provider error, already redacted)


def denied_tools(store, mission_id: str) -> frozenset:
    """The tool names the person turned off for this answer (budget "denied_tools"); empty for every answer without them."""
    try:
        budget = store.mission(mission_id).get("budget") or {}
    except KeyError:
        return frozenset()
    names = budget.get("denied_tools") or []
    return frozenset(str(n) for n in names) if isinstance(names, list) else frozenset()


# What a tool can change outside the answer, declared once so the approval gate and the wording the person reads agree.
# "saves": something the person sees outside this answer (a notebook table). "sends": text from this answer goes to a service
# outside this machine. When the mission asks for approval, a tool with an effect waits for the person before it runs.
EFFECTS = ("saves", "sends")
EFFECT_TEXT = {
    "saves": "It saves something you will see outside this answer.",
    "sends": "It sends text from this answer to a service outside this machine.",
}
APPROVAL_HEADER = "Approval"           # the question's header (12 characters at most); answers are keyed by it
APPROVE = "Approve"


def approval_required(store, mission_id: str) -> bool:
    """True when the person asked to approve each action that has an effect (budget "approve_actions"). Off by default, so
    the panel loop and every run without the option are unchanged."""
    budget = store.mission(mission_id).get("budget") or {}
    return bool(budget.get("approve_actions"))


def approval_payload(tool: "Tool", args: dict) -> dict:
    """The question the person answers before the tool runs: what it is, the arguments in words, and what it changes."""
    shown = "; ".join(f"{k}: {str(v)[:200]}" for k, v in sorted(args.items())) or "no arguments"
    text = (f"Prophet wants to run {tool.title or tool.name}.\n{shown[:600]}\n\n{EFFECT_TEXT[tool.effect]}\n\n"
            "Approve it, or reject it so the answer continues without it?")
    return {"questions": [{
        "question": text,
        "header": APPROVAL_HEADER,
        "multiSelect": False,
        "options": [{"label": APPROVE, "description": "Run it as shown."},
                    {"label": "Reject", "description": "Do not run it. The answer continues without it."}],
    }]}


@dataclass(frozen=True)
class Tool:
    name: str
    fn: Callable[[dict, str], Any]     # fn(args, idempotency_key) -> JSON-serialisable result
    idempotent: bool = False
    doc: str = ""                      # one line for the planner: what the tool does and its exact argument names
    title: str = ""                    # short noun for people, e.g. "Forecast"; the UI never shows the tool's code name
    activity: str = ""                 # present-tense phrase for a running step, e.g. "Forecasting the series"
    observe: Callable[[Any], Any] | None = None   # compact view of a result for the planner; the ledger keeps the full one
    context: Callable[[], str] | None = None      # live text the planner sees each turn (e.g. the workspace index); not stored
    effect: str = ""                              # "" (reads only), or one of EFFECTS: see the comment above

    def __post_init__(self):
        if self.effect and self.effect not in EFFECTS:
            raise ValueError(f"tool {self.name!r} declares an unknown effect {self.effect!r}; use one of {EFFECTS}")


def _json_key(key: Any, path: str) -> str:
    """A dict key as JSON writes it: a string stays; int, float, bool and None become the text json.dumps gives them."""
    if isinstance(key, np.generic):
        key = key.item()
    if isinstance(key, str):
        return str(key)
    if key is None or isinstance(key, (bool, int, float)):
        return json.dumps(key)
    raise TypeError(f"{path} has a {type(key).__name__} key, which cannot be stored as JSON; use strings or numbers")


def to_json_value(obj: Any, path: str = "result") -> Any:
    """The canonical form of a step or tool result, as the plain Python value a replay will read back (round 6n).

    Rules: numpy scalars become Python scalars (.item()); numpy arrays become lists (.tolist()); tuples become lists; dict
    keys become strings (as JSON writes them), and two keys that become the same string are refused; dict keys are sorted.
    Any other value, such as a date, an object or a DataFrame, is refused with a TypeError naming its path, rather than being
    stored as its str() and returned as a different value on replay. The result is stored and returned, so the first run
    and a replay see identical data."""
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, np.generic):
        return to_json_value(obj.item(), path)
    if isinstance(obj, str):
        return str(obj)
    if isinstance(obj, int):
        return int(obj)
    if isinstance(obj, float):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return to_json_value(obj.tolist(), path)
    if isinstance(obj, (list, tuple)):
        return [to_json_value(v, f"{path}[{i}]") for i, v in enumerate(obj)]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for key, value in obj.items():
            text = _json_key(key, path)
            if text in out:
                raise TypeError(f"{path} has two keys that become the same JSON key {text!r}")
            out[text] = to_json_value(value, f"{path}[{text!r}]")
        return {k: out[k] for k in sorted(out)}
    raise TypeError(f"{path} is a {type(obj).__name__}, which cannot be stored as JSON; return numbers, strings, booleans, "
                    "None, lists, tuples or dicts")


class ReplayDiverged(RuntimeError):
    """The program asked for another step than the one the ledger holds at that position (see runtime/carry.py)."""


class Ctx:
    def __init__(self, runtime: "Runtime", mission_id: str):
        self.rt = runtime
        self.store = runtime.store
        self.mission_id = mission_id
        self.step_idx = -1
        self.deadline = runtime.deadline
        # "lead" for the lead agent's calls, "delegated" while a sub-agent runs on this context (round 3, A5-01). The lane
        # is set by the program, so a replay charges the same calls to the same allowance.
        self.lane = "lead"
        self.on_step: Callable[[int, str, Any], None] | None = None

    def branch(self, base: int) -> "Ctx":
        """A context for work that runs beside this one (a parallel sub-agent). It shares the mission, store and runtime but
        numbers its steps from ``base``, a block of numbers no other branch or the parent uses, so concurrent work keeps a
        replay-stable order: the same program asks for the same step numbers on every run."""
        child = Ctx(self.rt, self.mission_id)
        child.step_idx = base - 1
        return child

    def _guard_time(self) -> None:
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise BudgetExceeded("max_seconds")
        if self.store.is_cancel_requested(self.mission_id):
            raise Cancelled()
        # A long mission keeps its lease alive as it works, so another runtime cannot take it over mid-run.
        self.store.renew_lease(self.mission_id, self.rt.owner, self.rt.lease_s)

    def seconds_left(self) -> float | None:
        """Seconds left in this segment's time allowance, or None when the mission has none (round 4, A5-06)."""
        return None if self.deadline is None else self.deadline - time.monotonic()

    def _allowance(self) -> tuple[str, int | None]:
        """The lead's calls are held to ``max_tool_calls``; a sub-agent's calls to ``max_delegated_calls``. Each lane is
        counted on its own, so a delegation cannot use up the lead's allowance (live Beijing: 44 delegated calls, lead
        forced to finish at 45 of 20). The count itself is taken inside the store's start transaction (audit F-05)."""
        which = "max_delegated_calls" if self.lane == "delegated" else "max_tool_calls"
        cap = self.rt.budget.get(which)
        return which, (None if cap is None else int(cap))

    def step(self, name: str, fn: Callable[["Ctx"], Any]) -> Any:
        self.step_idx += 1
        idx = self.step_idx
        rec = self.store.step_record(self.mission_id, idx)
        if rec is not None and rec["status"] == "done":
            # A replay must ask for the same step at the same position. A different name here means the program took
            # another path than the one stored, and returning the stored value would answer a different question.
            if rec["name"] != name:
                raise ReplayDiverged(f"replay diverged at step {idx}: the ledger has {rec['name']!r}, the program asked "
                                     f"for {name!r}")
            if self.on_step is not None:
                self.on_step(idx, name, rec["v"])
            return rec["v"]
        self._guard_time()
        out = to_json_value(fn(self), f"step {name!r}")     # canonical before the first return, so a replay matches it
        # The step's event is written with the step. If the position was finished meanwhile, the ledger's result is the one
        # returned, so the program never acts on a value the ledger does not hold (round 6m).
        if not self.store.finish_step(self.mission_id, idx, name, {"v": out}):
            out = self.store.step_record(self.mission_id, idx)["v"]
        if self.on_step is not None:
            self.on_step(idx, name, out)
        return out

    def call(self, tool: Tool, args: dict) -> Any:
        if self.step_idx < 0:
            raise RuntimeError("tool calls must happen inside ctx.step")
        key = idem_key(self.mission_id, self.step_idx, tool.name, args)
        rec = self.store.tool_get(key)
        if rec is not None and rec.status == "done":
            return rec.result
        if rec is not None and rec.status == "rejected":
            raise ArgumentRejected(rec.error or "the arguments were refused")
        if rec is not None and rec.status == "started" and not tool.idempotent:
            raise OutcomeUnknown(f"{tool.name} started in an earlier run and its outcome was not recorded")
        if rec is not None and rec.status == "failed" and not tool.idempotent:
            # The tool already ran and failed; it may have changed something before failing. Not re-run on resume.
            raise OutcomeUnknown(f"{tool.name} failed in an earlier run and is not idempotent, so it is not retried: "
                                 f"{rec.error or 'no detail'}")
        if tool.name in denied_tools(self.store, self.mission_id):
            # Refused before anything is recorded: the call never ran, so nothing is left to replay or to mark as unknown.
            raise ArgumentRejected(f"{tool.name} is turned off for this answer, so it was not run. Another tool remains "
                                   "available, and the answer can name what this tool could not check.")
        if tool.effect and approval_required(self.store, self.mission_id):
            # Asked before anything is recorded, so a rejected call leaves no record to replay. An answer already given is read
            # back by ask(), so a resumed run does not ask again.
            answers = self.ask(approval_payload(tool, args))
            if str((answers or {}).get(APPROVAL_HEADER, "")) != APPROVE:
                raise ArgumentRejected(f"the person did not approve {tool.title or tool.name}, so it was not run. Continue "
                                       "without it, and say in the answer what it would have checked.")
        self._guard_time()
        which, cap = self._allowance()
        if not self.store.tool_start_within(self.mission_id, self.step_idx, tool.name, args, key, lane=self.lane,
                                            cap=cap, exclude=UNCHARGED):
            raise BudgetExceeded(which)
        self.store.append_event(self.mission_id, "tool.started", {"tool": tool.name, "key": key})
        try:
            result = to_json_value(tool.fn(args, key), f"tool {tool.name!r} result")
        except Exception as exc:
            msg = redact(str(exc), TOOL_ERROR_CHARS)
            if is_argument_refusal(exc):
                self.store.tool_set(key, "rejected", error=msg)
                self.store.append_event(self.mission_id, "tool.rejected", {"tool": tool.name, "error": msg})
                raise ArgumentRejected(msg) from None
            self.store.tool_set(key, "failed", error=msg)
            self.store.append_event(self.mission_id, "tool.failed", {"tool": tool.name, "error": msg})
            raise
        self.store.tool_set(key, "done", result)
        self.store.append_event(self.mission_id, "tool.done", {"tool": tool.name, "key": key})
        return result

    def ask(self, payload: dict) -> dict:
        """Ask the user. Returns the answers once they exist; otherwise records the question and pauses."""
        if self.step_idx < 0:
            raise RuntimeError("ctx.ask must happen inside ctx.step")
        key = idem_key(self.mission_id, self.step_idx, "ask_user", payload)
        rec = self.store.tool_get(key)
        if rec is not None and rec.status == "done":
            return rec.result["answers"]
        self.store.tool_start(self.mission_id, self.step_idx, "ask_user", payload, key)
        # Opening the question checks for an answer in the same transaction, so an answer that arrived after the first read
        # above is used here and the question is not asked again (round 6m).
        qid = self.store.open_question(self.mission_id, key, payload)
        if qid is None:
            return self.store.tool_get(key).result["answers"]
        raise Paused(qid)


class _Heartbeat:
    """Renews a mission's lease on a timer while a step runs (audit F-01). One model or sandbox call can outlast the lease;
    without this, another runtime could take the mission over in the middle of the call. It stops when the run ends, and
    it never renews after a takeover: renew_lease only matches this owner, and the first refusal ends the thread."""

    def __init__(self, store: Store, mission_id: str, owner: str, lease_s: float):
        self._store, self._mission_id, self._owner, self._lease_s = store, mission_id, owner, lease_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, name=f"lease-heartbeat-{mission_id}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=max(1.0, self._lease_s))

    def _beat(self) -> None:
        interval = max(0.05, self._lease_s / 3)
        while not self._stop.wait(interval):
            try:
                self._store.renew_lease(self._mission_id, self._owner, self._lease_s)
            except LeaseLost:
                return                      # taken over by another runtime: this one never renews it again
            except Exception:  # noqa: BLE001 - a transient database error: the next beat tries again
                continue


class Runtime:
    def __init__(self, store: Store, owner: str | None = None):
        self.owner = owner or uuid.uuid4().hex
        # Every write this runtime makes is made as this owner, so the lease fence can tell it from another runtime.
        base = store._store if isinstance(store, LeaseBound) else store
        self._base = base
        self.store = LeaseBound(base, self.owner)
        self.deadline: float | None = None
        self.budget: dict = {}
        self.lease_s: float = 300.0
        self._heartbeat: _Heartbeat | None = None

    def _keep_stopped_draft(self, mission_id: str) -> None:
        """A stop keeps the answer the run was writing, labelled as an unchecked draft (gap analysis 2026-12-11: a stop
        discarded it). Only when no answer is stored and the draft has text; written while this runtime still holds the
        lease. Never raises: the stop itself must land."""
        try:
            mission = self.store.mission(mission_id)
            draft = (mission.get("draft_text") or "").strip()
            if draft and not mission.get("answer"):
                self.store.set_answer(mission_id, {"status": "cancelled", "stopped": True, "kept": "draft",
                                                   "answer": draft})
        except Exception:  # noqa: BLE001
            pass

    def run(self, mission_id: str, program: Callable[[Ctx], Any], *, lease_s: float = 300.0) -> dict:
        # A takeover can be detected by any write, including the ones after the program (the answer, the final status) and
        # the handlers below. Each of those would escape run() unless it is caught here, so a lost lease always ends as
        # lease_lost: this runtime writes nothing more and the new owner decides (store._fence).
        try:
            return self._run(mission_id, program, lease_s=lease_s)
        except LeaseLost:
            return {"status": "lease_lost"}
        finally:
            # Stopped after the run's own lease release, so no renewal can follow it.
            if self._heartbeat is not None:
                self._heartbeat.stop()
                self._heartbeat = None

    def _run(self, mission_id: str, program: Callable[[Ctx], Any], *, lease_s: float = 300.0) -> dict:
        mission = self.store.mission(mission_id)
        self.budget = dict(mission["budget"])
        self.budget.setdefault("max_delegated_calls", DELEGATED_CALLS)
        max_s = self.budget.get("max_seconds")
        # A run with a time limit for its answer stops the part when the limit is reached; the part that writes the answer
        # (finish_now) has its normal allowance.
        limit = self.budget.get("answer_after_s")
        if limit and not self.budget.get("finish_now"):
            left = max(float(limit) - float(self.budget.get("worked_s", 0)), 1.0)
            max_s = min(float(max_s), left) if max_s else left
        # Panel round 20261129-232627: the laptop hibernated for ten hours on a flat battery and every mission woke with its
        # thirty-minute allowance spent. The allowance is in-process only and counts working time: the monotonic clock,
        # which does not advance while the machine sleeps (mach_absolute_time on macOS).
        self.deadline = time.monotonic() + float(max_s) if max_s else None
        self.lease_s = lease_s
        self.store.acquire_lease(mission_id, self.owner, lease_s)
        self._heartbeat = _Heartbeat(self._base, mission_id, self.owner, lease_s)
        self._heartbeat.start()
        self.store.set_status(mission_id, "running")
        while True:
            try:
                result = program(Ctx(self, mission_id))
                break
            except Paused as p:
                # The pause is recorded only while the question is still open. An answer that landed during the pause
                # resumes the run here: the stored answer resolves the call, so nothing is asked again (round 6m).
                state = self.store.mark_waiting(mission_id, p.question_id)
                if state == "answered":
                    continue
                self.store.release_lease(mission_id, self.owner)
                if state == "cancelled":
                    self.store.set_status(mission_id, "cancelled")
                    return {"status": "cancelled"}
                return {"status": "waiting_user", "question": p.question_id}
            except Cancelled:
                self.store.close_open_questions(mission_id)
                self._keep_stopped_draft(mission_id)
                self.store.set_status(mission_id, "cancelled")
                self.store.release_lease(mission_id, self.owner)
                return {"status": "cancelled"}
            except LeaseLost:
                # Another runtime took the mission over. This one stops and writes nothing more: the new owner decides.
                return {"status": "lease_lost"}
            except OutcomeUnknown as exc:
                self.store.set_status(mission_id, "outcome_unknown")
                self.store.append_event(mission_id, "mission.outcome_unknown", {"reason": redact(str(exc))})
                self.store.release_lease(mission_id, self.owner)
                return {"status": "outcome_unknown", "reason": redact(str(exc))}
            except BudgetExceeded as exc:
                # The segment's allowance of time or tool calls is spent. That is a checkpoint, never a failure: the stored
                # steps stay, and the person continues with a fresh allowance (see MissionService.continue_mission).
                self.store.set_status(mission_id, "checkpoint")
                self.store.append_event(mission_id, "mission.checkpoint",
                                        {"which": exc.which, **({"detail": exc.detail} if exc.detail else {})})
                self.store.release_lease(mission_id, self.owner)
                return {"status": "checkpoint", "which": exc.which,
                        "reason": f"this part of the work reached its {exc.which} allowance"}
            except Exception as exc:
                msg = redact(f"{type(exc).__name__}: {exc}")
                if is_busy(exc):
                    # Another process held the ledger past every retry. The stored steps are sound, so the run can be
                    # resumed. Live, 30 December 2026: three working runs ended "failed" behind one long delete.
                    self.store.set_status(mission_id, "interrupted")
                    self.store.append_event(mission_id, "service.error", {"error": msg})
                    self.store.release_lease(mission_id, self.owner)
                    return {"status": "interrupted", "error": msg}
                self.store.set_status(mission_id, "failed")
                self.store.append_event(mission_id, "mission.failed", {"error": msg})
                self.store.release_lease(mission_id, self.owner)
                return {"status": "failed", "error": msg}
        self.store.set_answer(mission_id, result)
        # Report the goal's own outcome. A stalled or budget-capped run is not "completed" in the sense of "met".
        outcome = result.get("status") if isinstance(result, dict) else None
        mission_status = "completed" if outcome in (None, "met") else str(outcome)
        self.store.set_status(mission_id, mission_status)
        self.store.release_lease(mission_id, self.owner)
        return {"status": mission_status, "result": result}


__all__ = ["Runtime", "Ctx", "Tool", "Paused", "BudgetExceeded", "Cancelled", "ArgumentRejected", "LeaseHeld", "ReplayDiverged"]
