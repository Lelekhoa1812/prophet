"""Mission service: starts and resumes missions on background threads and exposes their state to the HTTP layer.

Motivation vs Logic
Motivation: a mission can run for minutes. The HTTP request that starts it must return at once, and an answer to a
question must resume the same mission without the browser holding it open.
Logic: each start or resume runs ``Runtime.run`` on a daemon thread. The durable store is the source of truth; the
service keeps no mission state of its own. A second start on a mission that is already running hits the lease and
returns a conflict rather than running twice. A notebook turn is a mission with a notebook link: its files and context
come from the notebook at the moment it starts, and it may keep tables for later turns.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from prophet_agent.cleanup import ledger_reader, mission_run_ids, remove_datasets, remove_runs, runs_still_named, unreferenced_datasets
from prophet_agent.datasets import DatasetStore
from prophet_agent import mentions
from prophet_agent.checkpoints import Checkpoints
from prophet_agent.notebooks import Notebooks
from prophet_agent.settings import Settings
from prophet_agent.runtime.goal import GoalConfig, goal_program
from prophet_agent.runtime.runner import DELEGATED_CALLS, UNCHARGED, Runtime, Tool
from prophet_agent.runtime.store import ACTIVE, CANCELLABLE, LeaseHeld, LeaseLost, Store, purge_missions
from prophet_agent.tools.notebook_tools import NotebookBinding
from prophet_agent.tools.opendata_tools import OpenDataContext
from prophet_agent.api.outcome import outcome_for
from prophet_agent.api.sharing import DEFAULT_SHARING, PolicyRefused, tools_allowed
from prophet_agent.research import keyed
from prophet_agent.usage import in_run
from prophet_agent.nim.providers import CATALOG, MODELS, PROVIDERS
from prophet_agent.nim.errors import NotConfigured

# Temporary chats (a quick forecast started with "temporary"): not listed in the history or found by search, and deleted
# this long after they end. Like a private window: nothing to tidy afterwards.
TEMPORARY_HOURS = 24
TEMPORARY_SQL = "COALESCE(json_extract(budget_json, '$.temporary'), 0) = 1"
TEMPORARY_ENDED = ("completed", "partial", "failed", "cancelled", "outcome_unknown", "interrupted")

BrainFactory = Callable[[], Any]
ToolsFactory = Callable[..., dict[str, Tool]]
DEFAULT_BUDGET = {"max_seconds": 1800}
# Owner, 2026-11-27: complex missions stopped short of their goal. A mission now continues by itself for up to five parts of
# 30 minutes, still only while each part adds checklist progress (see _auto_continue).
# Owner, 2026-11-27 (later): no boundary. A mission runs part after part, days and nights, until it finishes, waits for the
# person or is cancelled. A number in budget["auto_continue"] still caps one mission when the person sets it.
AUTO_CONTINUE_PARTS = None   # None: no limit on the parts a mission starts by itself
# Owner, 2026-12-30: runs on the planner model took 3 to 4 hours and one still had no answer. After this much working time
# (waiting on the person does not count) the run writes a partial answer from what it has; a follow-up carries the work on.
# budget["answer_after_s"] overrides it for one run; None or 0 means no limit.
ANSWER_AFTER_S = 5400
ANSWER_SLACK_S = 60.0      # a part that stops this close to the limit has reached it (a model call needs MIN_CALL_S)
# Statuses a person can continue or answer now from. The two legacy names are missions that stopped at a limit before
# checkpoints existed; their stored steps are intact, so they resume the same way instead of being stranded.
RESUMABLE_AT_CHECKPOINT = ("checkpoint", "budget_exhausted", "iteration_budget")
# What the person can do at a checkpoint whose token budget is used up (docs/prophet/CAP_PAUSE_SCOPE.md). Each id maps to an
# existing action: raise_budget changes the model's budget in Settings (the gate reads it on every call) and then continues;
# switch_model continues with continue_mission(model=...); answer_now and leave do not continue the spend.
BUDGET_CHOICES = (
    {"id": "raise_budget", "label": "Raise this model's token budget in Settings, then continue", "continues": True},
    {"id": "switch_model", "label": "Continue on another model", "continues": True},
    {"id": "answer_now", "label": "Answer now from the evidence so far (labelled partial)", "continues": False},
    {"id": "leave", "label": "Leave it paused", "continues": False},
)
# After a checkpoint caused by the language model service, the next automatic part waits this long first, doubling with each
# automatic part and capped at MODEL_SERVICE_WAIT_MAX_S. Live (2026-11-23): during a network outage both automatic parts
# restarted at once, failed again within seconds, and the missions sat at a checkpoint after the network came back.
MODEL_SERVICE_WAIT_S = 60.0
MODEL_SERVICE_WAIT_MAX_S = 300.0


LOCAL_TIME_FACTOR = 3     # a local model writes about a tenth as fast as a hosted one (measured 11 to 14 tok/s on vLLM), so a part gets 3x


def scale_for_local(budget: dict) -> dict:
    """A mission on an on-device model gets LOCAL_TIME_FACTOR times the time allowance of one part (capped at 4 hours), once.
    The vLLM RBA mission used its whole 1,800 s on 7 tool calls and checkpointed with every model call answered (147 of 147 OK)."""
    model = str(budget.get("model") or "")
    if model.startswith(("ollama/", "vllm/")) and not budget.get("local_time_scaled") and budget.get("max_seconds"):
        budget["max_seconds"] = min(14400, int(budget["max_seconds"]) * LOCAL_TIME_FACTOR)
        if budget.get("answer_after_s"):
            budget["answer_after_s"] = min(14400, budget["answer_after_s"] * LOCAL_TIME_FACTOR)
        budget["local_time_scaled"] = True
    return budget


class MissionService:
    def __init__(self, db_path: str | Path, brain_factory: BrainFactory, tools: dict[str, Tool],
                 goal_cfg: GoalConfig | None = None, *, tools_factory: ToolsFactory | None = None,
                 datasets: DatasetStore | None = None, settings: Settings | None = None):
        self.store = Store(db_path)
        # Per-notebook data sharing (A7-12). A row exists only once a notebook's setting differs from the default.
        with self.store._tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS notebook_sharing (notebook_id TEXT PRIMARY KEY, "
                      "web_research INTEGER NOT NULL DEFAULT 1, providers TEXT, paid_search INTEGER NOT NULL DEFAULT 1)")
            if "paid_search" not in {row[1] for row in c.execute("PRAGMA table_info(notebook_sharing)")}:
                c.execute("ALTER TABLE notebook_sharing ADD COLUMN paid_search INTEGER NOT NULL DEFAULT 1")
        # When a settings store is given, its limits override goal_cfg at every start, so a change applies to the next part.
        # Without one, goal_cfg is used as passed. The fallback store keeps its files beside the database, so a test never
        # writes the real .env; it serves the settings endpoints only.
        self._use_settings = settings is not None
        self.settings = settings or Settings(data_root=Path(db_path).parent, dotenv=Path(db_path).parent / ".env")
        self.brain_factory = brain_factory
        self.tools = tools                      # the catalogue, for listings
        self.tools_factory = tools_factory      # per-mission tools (they need the mission's files); None: use `tools`
        self.datasets = datasets or DatasetStore(Path(db_path).parent / "datasets")
        self.notebooks = Notebooks(self.store, self.datasets, Path(db_path).parent / "notebooks")
        self.checkpoints = Checkpoints(self.store, self.notebooks)
        self.goal_cfg = goal_cfg or GoalConfig()
        self.model_service_wait_s = MODEL_SERVICE_WAIT_S   # 0 in tests
        self._sleep, self._clock = time.sleep, time.monotonic
        self._threads: dict[str, threading.Thread] = {}
        # Missions whose worker has decided to exit and will start nothing more. A start may then begin a new worker while the
        # old one is still returning. Set and read only under self._lock.
        self._exiting: set[str] = set()
        self._lock = threading.Lock()
        # Missions a previous process left running would otherwise block their notebook forever.
        self.interrupted_at_start = self.store.interrupt_orphans()
        self._stop = threading.Event()
        from prophet_agent.runtime import notes
        notes.attach(self.store)    # the planner reads mid-run notes from this store
        self._sweeper = threading.Thread(target=self._sweep_loop, daemon=True, name="orphan-sweeper")
        self._sweeper.start()
        self._resume_interrupted_sides(self.interrupted_at_start)

    def close(self, timeout: float = 5.0) -> None:
        """Stop the orphan sweeper and wait for it to exit. Called when the API app shuts down, so the sweeper never runs
        against a store that its owner has finished with. Safe to call more than once."""
        self._stop.set()
        if self._sweeper is not threading.current_thread():
            self._sweeper.join(timeout)

    # A restart inside a dead worker's lease window leaves its mission "running" with nobody behind it. The startup pass
    # cannot tell that from a live one, so the same check runs on a timer: once the lease lapses, the mission is marked
    # interrupted and can be resumed. Missions with a live thread here are never touched.
    SWEEP_EVERY_S = 30.0

    def running_count(self) -> int:
        """Missions this process is running now (a live worker thread, not one that is exiting). The API's limit reads it."""
        with self._lock:
            return sum(1 for mid, t in self._threads.items() if t.is_alive() and mid not in self._exiting)

    def sweep(self) -> list[str]:
        with self._lock:
            live = [mid for mid, t in self._threads.items() if t.is_alive()]
        interrupted = self.store.interrupt_orphans(exclude=live)
        from prophet_agent.api.side_agents import notify_completion, pending_notifications
        # A lost side worker is replayed through the ordinary mission ledger. If it had an
        # ambiguous non-idempotent call, Runtime stops it as outcome_unknown before repeating it.
        self._resume_interrupted_sides(interrupted)
        for side_id in pending_notifications(self.store):
            notify_completion(self.store, side_id)
        self.sweep_temporary()      # temporary chats past their time; the list never shows them, so nothing a user sees moves
        return interrupted

    def _resume_interrupted_sides(self, mission_ids: list[str] | None = None) -> None:
        # Include records interrupted on a previous sweep (for example while a notebook policy blocked resume)
        # and old `created` records left between atomic creation and the endpoint's start call.
        now = time.time()
        with self.store.lock:
            rows = self.store.conn.execute(
                "SELECT m.id FROM side_missions s JOIN missions m ON m.id=s.side_mission_id "
                "WHERE m.cancel_requested=0 AND m.lease_until<=? AND "
                "(m.status='interrupted' OR (m.status='created' AND m.updated<?)) "
                "ORDER BY m.updated LIMIT 100", (now, now - 5.0)).fetchall()
        candidates = {str(r[0]) for r in rows}
        if mission_ids:
            candidates.update(m for m in mission_ids if self.store.side_link(m) is not None)
        for mission_id in sorted(candidates):
            if self.store.side_link(mission_id) is None:
                continue
            try:
                self.start(mission_id)
            except (LeaseHeld, PolicyRefused, ValueError, NotConfigured):
                # A live owner, deleted context, or current sharing policy can prevent safe replay.
                # Leave the durable interrupted mission visible for a later explicit resume.
                continue

    def _sweep_loop(self) -> None:
        while not self._stop.wait(self.SWEEP_EVERY_S):
            try:
                self.sweep()
            except Exception as exc:                # a closed store at shutdown, or a busy database: try again next time
                if self._stop.is_set():
                    return
                # The store was closed under the sweeper (its owner finished with it, without calling close()). Nothing is
                # left to sweep, and retrying every 30 seconds would only repeat the same warning.
                if isinstance(exc, sqlite3.ProgrammingError) and "closed database" in str(exc):
                    logging.getLogger(__name__).info("orphan sweeper stopped: the store is closed")
                    return
                logging.getLogger(__name__).warning("orphan sweep failed: %s", type(exc).__name__)

    # -- one-off missions ----------------------------------------------------------------------------------------

    def _top_up(self, mission_id: str, budget: dict) -> None:
        """A new part's allowance. The lead has no tool-call cap, so a stored cap from an earlier part is removed.
        Sub-agent calls are topped up by their own grant, counted the way the runtime counts that lane (round 3, A5-01)."""
        budget.pop("max_tool_calls", None)
        delegated = self.store.count_tool_calls(mission_id, exclude=UNCHARGED, lane="delegated")
        budget["max_delegated_calls"] = delegated + DELEGATED_CALLS

    def default_budget(self) -> dict:
        return self.settings.default_budget() if self._use_settings else dict(DEFAULT_BUDGET)

    def create(self, goal: str, budget: dict | None = None, dataset_ids: list[str] | None = None,
               model: str | None = None, temporary: bool = False, denied_tools: list[str] | None = None,
               plan_first: bool = False, approve_actions: bool = False) -> str:
        from prophet_agent.runtime.capabilities import expand_selections
        goal = expand_selections(goal, self.tools)
        from prophet_agent.runtime.commands import parse_command, mission_brief
        if command := parse_command(mentions.plain(goal)):
            mission_brief(command)   # reject an empty command before persisting a mission
            if command.kind == "btw":
                raise ValueError("/btw needs an existing session; send it from that session's composer")
        budget = dict(budget or self.default_budget())
        budget.setdefault("answer_after_s", ANSWER_AFTER_S)
        # A file picked with @ is attached even when it was not in the attachment list; one that no longer exists is text.
        dataset_ids = self._with_mentioned_files(goal, dataset_ids)
        if dataset_ids:
            for did in dataset_ids:
                self.datasets.get(did)          # KeyError for an unknown id, before any mission row exists
            budget["dataset_ids"] = list(dataset_ids)
        if model is not None:
            budget["model"] = model             # the catalog id the planner uses; absent means the default chain
        if temporary:
            budget["temporary"] = True          # out of the history and search; deleted TEMPORARY_HOURS after it ends
        if denied_tools:
            known = set(self.tools) if isinstance(self.tools, dict) else {t.name for t in self.tools}
            unknown = sorted(set(denied_tools) - known)
            if unknown:
                raise ValueError("unknown tool name(s): " + ", ".join(unknown))
            budget["denied_tools"] = sorted(set(denied_tools))     # turned off for this answer: each call is refused
        if plan_first:
            budget["plan_first"] = True         # a plan is written and the person approves it before the first tool runs
        if approve_actions:
            budget["approve_actions"] = True    # each tool that saves or sends waits for the person's approval before it runs
        from prophet_agent.runtime.capabilities import selected_capabilities
        if any(p.kind in ("skill", "tool") for p in mentions.parse(goal)):
            budget["capability_selections"] = selected_capabilities(goal, self.tools)
        scale_for_local(budget)
        mission_id = self.store.create_mission(goal, budget)
        self._name(mission_id, mentions.plain(goal))
        return mission_id

    def create_side_mission(self, parent_mission_id: str, task: str, request_key: str,
                            model: str | None = None) -> str:
        """Create (but do not start) one idempotent independent /btw mission for an existing turn.

        ``request_key`` is generated by the caller from the parent command/message identity. Reusing it with
        the same task returns the same child; reusing it for different text is rejected.
        """
        if not request_key or not task.strip():
            raise ValueError("request key and task are required")
        from prophet_agent.runtime.commands import Command, mission_brief
        parent = self.store.mission(parent_mission_id)
        link = self.store.side_link(parent_mission_id)
        root_id = link["root_mission_id"] if link else parent_mission_id
        root = self.store.mission(root_id)
        # Store the user's command text as the visible turn; _build_program expands it only for the planner.
        stored_goal = "/btw " + task.strip()
        mission_brief(Command("btw", task.strip()))   # validate empty/unsupported commands before persistence
        from prophet_agent.runtime.capabilities import expand_selections, selected_capabilities
        policy_nb = root.get("notebook_id")
        sharing = self.get_sharing(policy_nb) if policy_nb else None
        allowed_tools = tools_allowed(self.tools, sharing) if sharing else self.tools
        expanded = expand_selections(stored_goal, allowed_tools)
        # Start from a fresh mission budget. Root iteration/checkpoint state and chosen capabilities belong to the
        # parent turn and must never constrain or silently broaden this side request.
        budget = dict(self.default_budget())
        budget.setdefault("answer_after_s", ANSWER_AFTER_S)
        # A copied allowlist is an immutable ceiling. The root's live sharing policy is checked again on every start.
        root_budget = root["budget"]
        budget["dataset_ids"] = list(root_budget.get("dataset_ids", []))
        if model is not None:
            budget["model"] = model
        if sharing:
            chosen = self._allowed_model(sharing, budget.get("model"))
            if chosen is not None:
                budget["model"] = chosen
        dataset_ids = self._with_mentioned_files(expanded, budget["dataset_ids"])
        # A side request cannot acquire a file that the root turn itself did not have.
        allowed_dataset_ids = set(root_budget.get("dataset_ids", []))
        budget["dataset_ids"] = [did for did in dataset_ids if did in allowed_dataset_ids]
        if any(p.kind in ("skill", "tool") for p in mentions.parse(expanded)):
            budget["capability_selections"] = selected_capabilities(expanded, allowed_tools)
        budget["side_parent_context"] = self._side_context(parent, root)
        budget.pop("auto_continue", None)
        budget.pop("carry", None)              # the parent's own place in its ledger (runtime/carry.py)
        side_id = self.store.create_mission(stored_goal, budget, side_parent_id=parent_mission_id,
                                            side_root_id=root_id, side_request_key=request_key)
        return side_id

    SIDE_NOTEBOOK_CHARS = 4500   # recent exchanges of the notebook the side request can see
    SIDE_CONTEXT_CHARS = 7500

    def _side_context(self, parent: dict, root: dict) -> str:
        """A bounded task/evidence snapshot, deliberately excluding parent transcripts and tool history.

        Mission 17: the notebook part was cut to 1,600 characters of a 3,600-character whole, so a side question saw little
        of the conversation it was asked in (Claude Code's /btw sees the conversation, replaying the newest exchanges).
        The bounds are wider; the parent's tool transcript stays out."""
        bits = ["Parent mission request: " + str(parent["goal"])[:1200]]
        answer = parent.get("answer")
        if answer is not None:
            text = answer.get("text", answer) if isinstance(answer, dict) else answer
            bits.append("Parent's current answer/evidence snapshot: " + str(text)[:1400])
        if root["id"] != parent["id"]:
            bits.append("Root mission request: " + str(root["goal"])[:800])
        notebook_id = root.get("notebook_id")
        if notebook_id:
            snapshot = self.notebooks.context(notebook_id, before_seq=root.get("seq"))
            if snapshot:
                bits.append("Bounded notebook evidence snapshot: " + snapshot[:self.SIDE_NOTEBOOK_CHARS])
        return "\n\n".join(bits)[:self.SIDE_CONTEXT_CHARS]

    def _with_mentioned_files(self, goal: str, dataset_ids: list[str] | None) -> list[str]:
        known = []
        for did in mentions.file_ids(goal):
            try:
                self.datasets.get(did)
            except KeyError:
                continue
            known.append(did)
        return mentions.merge_ids(dataset_ids or [], known)

    def _name(self, mission_id: str, text: str) -> None:
        """Save a fallback name now and let the model improve it in the background."""
        from prophet_agent.api.titles import fallback_title, name_in_background

        self.set_title(mission_id, fallback_title(text), _quiet=True)
        name_in_background(text, lambda t: self.set_title(mission_id, t, _quiet=True))

    def set_title(self, mission_id: str, title: str, *, _quiet: bool = False) -> None:
        """Rename a quick forecast. Raises KeyError for an unknown one and ValueError for an empty name."""
        clean = " ".join(title.split())[:60]
        if not clean:
            raise ValueError("a name cannot be empty")
        with self.store.lock:
            cur = self.store.conn.execute("UPDATE missions SET title=? WHERE id=? AND notebook_id IS NULL", (clean, mission_id))
            if cur.rowcount == 0 and not _quiet:
                raise KeyError(mission_id)

    def set_pinned(self, mission_id: str, pinned: bool) -> None:
        with self.store.lock:
            cur = self.store.conn.execute("UPDATE missions SET pinned=? WHERE id=? AND notebook_id IS NULL", (1 if pinned else 0, mission_id))
            if cur.rowcount == 0:
                raise KeyError(mission_id)

    def delete(self, mission_id: str) -> None:
        """Permanently remove a quick forecast and its run history. A running one must be stopped first."""
        # The status and the lease are read in the same transaction as the purge, so a run that starts in another process
        # between a check and the delete cannot lose its ledger under it. Audit F-07: the in-process check is the one start()
        # uses (_busy), made under the same service lock, so a run whose worker is alive but has not yet taken a lease
        # cannot be purged under it.
        with self._lock:
            if self._busy(mission_id):
                raise ValueError("this forecast is still running; stop it first")
            with self.store._tx() as c:
                row = c.execute("SELECT status, lease_owner, lease_until, budget_json FROM missions "
                                "WHERE id=? AND notebook_id IS NULL", (mission_id,)).fetchone()
                if row is None:
                    raise KeyError(mission_id)
                held = row["lease_owner"] is not None and row["lease_until"] > time.time()
                if row["status"] in ACTIVE or held:
                    # Audit F-12: a forecast that was never started is not "running"; cancelling it is the way to remove it.
                    if row["status"] == "created" and not held:
                        raise ValueError("this forecast has not started; cancel it first")
                    raise ValueError("this forecast is still running; stop it first")
                dataset_ids = json.loads(row["budget_json"]).get("dataset_ids", [])
                children = c.execute("SELECT m.id,m.status,m.lease_owner,m.lease_until,m.budget_json FROM side_missions s "
                                     "JOIN missions m ON m.id=s.side_mission_id WHERE s.root_mission_id=?", (mission_id,)).fetchall()
                if any(ch["status"] in ACTIVE or (ch["lease_owner"] is not None and ch["lease_until"] > time.time()) for ch in children):
                    raise ValueError("this forecast has a side request still running; stop it first")
                child_ids = [ch["id"] for ch in children]
                child_datasets = [did for ch in children for did in json.loads(ch["budget_json"]).get("dataset_ids", [])]
                purge_ids = child_ids + [mission_id]
                run_ids = mission_run_ids(c, purge_ids)
                purge_missions(c, purge_ids)
                dataset_ids.extend(child_datasets)
                orphans = unreferenced_datasets(c, dataset_ids)
        # Files go after the commit: the run folder (outputs, copies of inputs) and any attached file nothing else uses.
        with ledger_reader(self.store.path) as read:
            run_ids -= runs_still_named(read, run_ids)   # a fork may still use a run folder this forecast made
        remove_runs(run_ids)
        remove_datasets(self.datasets.root, orphans)
        with self._lock:
            t = self._threads.get(mission_id)
            if t is None or not t.is_alive():
                self._threads.pop(mission_id, None)

    # -- notebook turns ------------------------------------------------------------------------------------------

    def create_turn(self, notebook_id: str, goal: str, model: str | None = None,
                    approve_actions: bool = False, plan_first: bool = False, time_limit: bool = True) -> str:
        """A new question in a notebook. Raises KeyError for an unknown notebook and NotebookBusy while one runs."""
        self.notebooks.get(notebook_id)
        from prophet_agent.runtime.capabilities import expand_selections
        goal = expand_selections(goal, tools_allowed(self.tools, self.get_sharing(notebook_id)))
        from prophet_agent.runtime.commands import parse_command, mission_brief
        if command := parse_command(mentions.plain(goal)):
            mission_brief(command)
            if command.kind == "btw":
                raise ValueError("/btw needs the side-agent endpoint for the current session")
        with self.store.lock:   # the shared connection is not safe to use from two request threads at once
            last = self.store.conn.execute(
                "SELECT id FROM missions WHERE notebook_id=? AND dropped_by IS NULL ORDER BY seq DESC LIMIT 1", (notebook_id,)).fetchone()
        # The notebook's provider rule is checked before any row is written. With every provider allowed this is the model as sent.
        chosen = self._allowed_model(self.get_sharing(notebook_id), model)
        budget = self.default_budget()
        if time_limit:
            budget.setdefault("answer_after_s", ANSWER_AFTER_S)
        else:
            budget["answer_after_s"] = None
        from prophet_agent.runtime.capabilities import selected_capabilities
        if any(p.kind in ("skill", "tool") for p in mentions.parse(goal)):
            budget["capability_selections"] = selected_capabilities(goal, tools_allowed(self.tools, self.get_sharing(notebook_id)))
        if chosen is not None:
            budget["model"] = chosen
        if approve_actions:
            budget["approve_actions"] = True    # each tool that saves or sends waits for the person's approval before it runs
        if plan_first:
            budget["plan_first"] = True         # a plan is written and the person approves it before the first tool runs
        scale_for_local(budget)
        turn_id = self.store.create_mission(goal, budget, notebook_id=notebook_id,
                                            parent_turn_id=last["id"] if last else None)
        if last is None:
            self._name_notebook(notebook_id, mentions.plain(goal))
        return turn_id

    def _name_notebook(self, notebook_id: str, goal: str) -> None:
        """Name an untitled notebook after its first question. A notebook already named (for example after its first file) keeps its name."""
        from prophet_agent.api.titles import fallback_title, name_in_background

        with self.store.lock:
            row = self.store.conn.execute("SELECT title FROM notebooks WHERE id=?", (notebook_id,)).fetchone()
        if row is None or row["title"] != "New notebook":
            return
        fallback = fallback_title(goal)
        with self.store._tx() as c:
            c.execute("UPDATE notebooks SET title=? WHERE id=? AND title='New notebook'", (fallback, notebook_id))
        if self.get_sharing(notebook_id)["providers"] is not None:
            return      # the naming model is the default provider, which this notebook may not allow: the fallback stays

        def improve(title: str) -> None:
            # Replace the fallback only while it is still there, so a rename made in the meantime wins.
            with self.store._tx() as c:
                c.execute("UPDATE notebooks SET title=? WHERE id=? AND title=?", (title, notebook_id, fallback))

        name_in_background(goal, improve)

    # -- what a mission runs with --------------------------------------------------------------------------------

    def files_context(self, mission: dict) -> str:
        """What the planner is told before it reads the goal: the notebook's context for a turn, or the file names."""
        if mission.get("notebook_id"):
            return self.notebooks.context(mission["notebook_id"], before_seq=mission.get("seq"))
        side_context = mission["budget"].get("side_parent_context", "")
        ids = mission["budget"].get("dataset_ids", [])
        if not ids:
            return side_context
        names = self.datasets.mount(ids)
        lines = [f"- {n} ({self.datasets.get(i)['bytes']:,} bytes)" for (n, _), i in zip(names.items(), ids)]
        files = "Files the person attached (use these exact names; they are in in/ for analysis code):\n" + "\n".join(lines)
        return "\n\n".join(p for p in (side_context, files) if p)

    def mentions_context(self, mission: dict, tools: dict[str, Tool] | None = None) -> str:
        """What the planner is told about the skills, tools and files the person picked with / and @.

        Each pick is checked against what exists now: a playbook that is in the library, a tool the mission has, a file the
        person (or the notebook) holds. Anything else stays plain text and is never an error."""
        goal = mission["goal"]
        if not mentions.parse(goal):
            return ""
        from prophet_agent.skills import canonical, list_skills, read_skill

        titles = {s["name"]: s["title"] for s in list_skills()}
        catalogue = tools if tools is not None else self.tools_for(mission)
        nb = mission.get("notebook_id")

        def skill_body(name: str):
            key = canonical(name)          # an old skill id in a stored message still loads its playbook
            if key is None:
                return None
            return titles[key], read_skill(key)

        def tool_info(name: str):
            t = catalogue.get(name)
            return (t.title or t.name, t.doc or t.activity or t.title or t.name) if t else None

        def file_name(ident: str):
            if nb:
                try:
                    src = self.notebooks.source(ident)
                    if src["notebook_id"] == nb and not src["removed"]:
                        return src["name"]
                except KeyError:
                    pass
            try:
                return self.datasets.get(ident)["name"]
            except KeyError:
                return None

        if "capability_selections" in mission["budget"]:
            # Capabilities are supplied from the durable contracts step. Files retain their existing attachment context.
            return mentions.context_block(goal, skill_body=lambda _: None, tool_info=lambda _: None, file_name=file_name)
        return mentions.context_block(goal, skill_body=skill_body, tool_info=tool_info, file_name=file_name)

    def tools_for(self, mission: dict) -> dict[str, Tool]:
        """The mission's tools. A notebook with web research off never gets the research tools, whatever the factory offers."""
        tools = self._mission_tools(mission)
        policy_nb = self._side_policy_notebook(mission)
        return tools_allowed(tools, self.get_sharing(policy_nb)) if policy_nb else tools

    def _side_policy_notebook(self, mission: dict) -> str | None:
        if mission.get("notebook_id"):
            return mission["notebook_id"]
        link = self.store.side_link(mission["id"])
        if not link:
            return None
        root = self.store.mission(link["root_mission_id"])
        return root.get("notebook_id")

    def _mission_tools(self, mission: dict) -> dict[str, Tool]:
        if self.tools_factory is None:
            return self.tools
        opendata = OpenDataContext(self.datasets, lambda did: self._attach_dataset(mission["id"], did))
        downloaded = self.datasets.mount(mission["budget"].get("dataset_ids", []))
        nb = mission.get("notebook_id")
        side_link = self.store.side_link(mission["id"]) if not nb else None
        inherited_nb = self._side_policy_notebook(mission) if side_link else None
        if nb or inherited_nb:
            # SciRes-20261124-123136 is a notebook turn. This branch used to skip the dataset store, so web_fetch
            # could see the NOAA file and still leave it unmounted. The sandbox then read a leftover file in /tmp.
            mounts = self.notebooks.mounts(nb or inherited_nb)
            mounts.update(self.notebooks.derived_mounts(nb or inherited_nb))
            for name, path in downloaded.items():
                if path in mounts.values():
                    continue
                chosen = name
                stem, suffix, n = Path(name).stem, Path(name).suffix, 1
                while chosen in mounts:
                    n += 1
                    chosen = f"{stem}_{n}{suffix}"
                mounts[chosen] = path
            binding = NotebookBinding(self.notebooks, nb, mission["id"]) if nb else None
            return self.tools_factory(mounts, binding, opendata=opendata)
        return self.tools_factory(downloaded, opendata=opendata)

    def _attach_dataset(self, mission_id: str, dataset_id: str) -> None:
        """Record a dataset one of the mission's tools downloaded in its dataset_ids, so its tools mount it from the next build."""
        budget = dict(self.store.mission(mission_id)["budget"])
        ids = list(budget.get("dataset_ids", []))
        if dataset_id not in ids:
            budget["dataset_ids"] = ids + [dataset_id]
            self._store_budget(mission_id, budget)

    # -- per-notebook data sharing (A7-12) -----------------------------------------------------------------------

    def get_sharing(self, notebook_id: str) -> dict:
        """web_research (bool) and providers (sorted names, or None for every configured provider). KeyError for no notebook."""
        self.notebooks.get(notebook_id)
        with self.store.lock:
            row = self.store.conn.execute(
                "SELECT web_research, providers, paid_search FROM notebook_sharing WHERE notebook_id=?",
                (notebook_id,)).fetchone()
        if row is None:
            return dict(DEFAULT_SHARING)
        return {"web_research": bool(row["web_research"]), "paid_search": bool(row["paid_search"]),
                "providers": json.loads(row["providers"]) if row["providers"] is not None else None}

    def set_sharing(self, notebook_id: str, patch: dict) -> dict:
        """Change only the keys in ``patch``. Already checked by sharing.normalise_patch. KeyError for no notebook."""
        current = self.get_sharing(notebook_id)
        current.update(patch)
        with self.store._tx() as c:
            c.execute("INSERT INTO notebook_sharing (notebook_id, web_research, providers, paid_search) VALUES (?,?,?,?) "
                      "ON CONFLICT(notebook_id) DO UPDATE SET web_research=excluded.web_research, "
                      "providers=excluded.providers, paid_search=excluded.paid_search",
                      (notebook_id, int(current["web_research"]),
                       None if current["providers"] is None else json.dumps(current["providers"]),
                       int(current["paid_search"])))
        return current

    def _allowed_model(self, sharing: dict, model: str | None) -> str | None:
        """The model a notebook turn runs on under its provider rule. With every provider allowed the choice is returned as
        sent (None stays None, so the default chain applies as before). A chosen model from a provider the notebook does not
        allow is refused. Without a choice, the first allowed provider that is turned on and ready supplies its first
        enabled model. Raises PolicyRefused."""
        allowed = sharing["providers"]
        if allowed is None:
            return model
        if model is not None:
            info = MODELS.get(model)
            if info is None:
                raise PolicyRefused("that model is not in the catalogue")
            if info.provider not in allowed:
                raise PolicyRefused(f"This notebook does not let {PROVIDERS[info.provider].label} receive its data. "
                                    "Choose a model from a provider it allows, or change the notebook's sharing settings.")
            return model
        for name in PROVIDERS:
            if name not in allowed or not self.settings.provider_enabled(name) or not self.settings.provider_ready(name):
                continue
            ids = [m.id for m in CATALOG if m.provider == name and self.settings.model_enabled(m.id)
                   and self.settings._servable(m.id)]
            if ids:
                return ids[0]
        raise PolicyRefused("No model provider this notebook allows is turned on and ready. Allow one in the notebook's "
                            "sharing settings, or set up its key in Settings.")

    def _sharing_budget(self, mission: dict) -> dict:
        """The mission's budget under its notebook's rules (a copy). Missions outside a notebook are not affected. Raises PolicyRefused."""
        budget = dict(mission["budget"])
        nb = self._side_policy_notebook(mission)
        if nb:
            chosen = self._allowed_model(self.get_sharing(nb), budget.get("model"))
            if chosen is not None:
                budget["model"] = chosen
        return budget

    # -- running -------------------------------------------------------------------------------------------------

    def _build_program(self, mission: dict) -> Callable:
        """The goal program for a mission as its budget stands now (segment, tool allowance, answer-now flag)."""
        budget = mission["budget"]
        base = self.settings.goal_config(self.goal_cfg) if self._use_settings else self.goal_cfg
        cfg = replace(base, tool_budget=budget.get("max_tool_calls"),
                      segment=int(budget.get("segment", 0)), finish_now=bool(budget.get("finish_now", False)),
                      selections=tuple(budget.get("capability_selections", [])),
                      plan_first=bool(budget.get("plan_first", False)),
                      research_plan=True, reader_review=True)
        # A mission with a chosen model gets a brain for that model alone; without one the factory is called as before.
        model = budget.get("model")
        brain = self.brain_factory(model) if model else self.brain_factory()
        tools = self.tools_for(mission)
        context = "\n\n".join(p for p in (self.mentions_context(mission, tools), self.files_context(mission)) if p)
        from prophet_agent.runtime.commands import parse_command, mission_brief
        goal = mentions.plain(mission["goal"])
        command = parse_command(goal)
        if command and command.kind in ("agents", "btw"):
            goal = mission_brief(command)
            if command.kind == "agents":
                cfg = replace(cfg, orchestrate=True)
        return goal_program(goal, tools, brain, cfg, context)

    # -- quick answers -------------------------------------------------------------------------------------------

    def create_quick(self, goal: str, model: str | None = None, notebook_id: str | None = None,
                     temporary: bool = False) -> str:
        """A quick answer: one web search and one model reply, stored as a run with mode "quick" (see quick_answer.py).
        In a notebook it is the next turn, under the notebook's rules: no search when web research is off, and only a model
        the notebook lets receive its data. The notebook's files are not read. Raises KeyError, NotebookBusy, PolicyRefused."""
        from prophet_agent.api.quick_answer import QUICK_MODE
        budget: dict = {"mode": QUICK_MODE}
        last = None
        if notebook_id is not None:
            self.notebooks.get(notebook_id)
            sharing = self.get_sharing(notebook_id)
            self._quick_allowed(sharing)
            model = self._allowed_model(sharing, model)
            with self.store.lock:
                last = self.store.conn.execute(
                    "SELECT id FROM missions WHERE notebook_id=? AND dropped_by IS NULL ORDER BY seq DESC LIMIT 1",
                    (notebook_id,)).fetchone()
        if model is not None:
            budget["model"] = model
        if temporary and notebook_id is None:
            budget["temporary"] = True
        if notebook_id is None:
            mission_id = self.store.create_mission(goal, budget)
            self._name(mission_id, mentions.plain(goal))
        else:
            mission_id = self.store.create_mission(goal, budget, notebook_id=notebook_id,
                                                   parent_turn_id=last["id"] if last else None)
            if last is None:
                self._name_notebook(notebook_id, mentions.plain(goal))
        return mission_id

    @staticmethod
    def _quick_allowed(sharing: dict) -> None:
        if not sharing.get("web_research", True):
            raise PolicyRefused("This notebook has web research turned off, so a quick answer cannot search. Send it as a "
                                "full run, or turn web research on in the notebook's sharing settings.")

    def _start_quick(self, mission_id: str, mission: dict) -> None:
        """Called with self._lock held. The thread is registered like a mission's, so the orphan sweep leaves it alone."""
        from prophet_agent.api import quick_answer
        if mission.get("notebook_id"):
            self._quick_allowed(self.get_sharing(mission["notebook_id"]))    # sharing may have changed since it was asked
        model = (mission.get("budget") or {}).get("model")
        store = self.store
        ask = self.quick_ask(model) if self.quick_ask else quick_answer.model_asker(
            model, on_text=lambda text: store.set_draft(mission_id, text))     # the reply shows as it is written
        research = self.quick_research or quick_answer.default_research
        # A follow-up's search query is written by the same model, without streaming (it is not the reply).
        rewrite = None
        if quick_answer.refers_back(mentions.plain(mission["goal"])):
            rewrite = self.quick_ask(model) if self.quick_ask else quick_answer.model_asker(model)
        t = threading.Thread(target=in_run(mission_id, quick_answer.run),
                             args=(self.store, mission_id, mentions.plain(mission["goal"]), ask, research, rewrite),
                             daemon=True, name=f"quick-{mission_id[:8]}")
        self._threads[mission_id] = t
        t.start()

    quick_ask: Callable[[str | None], Callable[[str], str | None]] | None = None    # tests replace the model call
    quick_research: Callable[[str, str], dict] | None = None                        # and the web search

    def start(self, mission_id: str) -> None:
        """Run (or resume) the mission on a background thread. Raises LeaseHeld if it is already running."""
        with self._lock:
            if self._busy(mission_id):
                raise LeaseHeld(f"mission {mission_id} is already running")
            mission = self.store.mission(mission_id)
            if mission.get("dropped_by"):
                raise ValueError("this question was removed by a rewind; undo the rewind to use it again")
            self._apply_search_setting(mission)
            if (mission.get("budget") or {}).get("mode") == "quick":
                self._start_quick(mission_id, mission)
                return
            program = self._resume_program(mission)
            self._exiting.discard(mission_id)
            # A unique owner per start: two runtimes that share an owner string would each pass the lease check.
            runtime = Runtime(self.store, owner=f"api-{uuid.uuid4().hex}")
            t = threading.Thread(target=in_run(mission_id, self._run), args=(runtime, mission_id, program), daemon=True)
            self._threads[mission_id] = t
            t.start()

    def _apply_search_setting(self, mission: dict) -> None:
        """The notebook's rule on the paid search keys, read at every start. A side request follows its root's notebook."""
        notebook_id = mission.get("notebook_id")
        if not notebook_id:
            link = self.store.side_link(mission["id"])
            notebook_id = self.store.mission(link["root_mission_id"]).get("notebook_id") if link else None
        keyed.free_only(mission["id"], bool(notebook_id) and not self.get_sharing(notebook_id)["paid_search"])

    def _resume_program(self, mission: dict) -> Callable:
        """The program for the mission as it stands. The notebook's provider rule applies to every start, including a resume,
        and is checked before a thread exists. Raises PolicyRefused."""
        budget = self._sharing_budget(mission)
        budget.pop("max_tool_calls", None)   # a stored lead cap does not apply; the lead has no tool-call cap
        if budget != mission["budget"]:
            self._store_budget(mission["id"], budget)
            mission = self.store.mission(mission["id"])
        return self._build_program(mission)

    def _busy(self, mission_id: str) -> bool:
        """True when this service's worker is running the mission, or a runtime in any process holds its lease now. The
        database answers the second part, because another process's runtime is invisible to this service's thread list.
        Caller holds self._lock."""
        t = self._threads.get(mission_id)
        if t is not None and t.is_alive() and mission_id not in self._exiting:
            return True
        with self.store.lock:
            row = self.store.conn.execute("SELECT lease_owner, lease_until FROM missions WHERE id=?", (mission_id,)).fetchone()
        return row is not None and row["lease_owner"] is not None and row["lease_until"] > time.time()

    def _refuse_if_running(self, mission_id: str) -> None:
        """Raise LeaseHeld before anything is written, when the mission is running here or in another process."""
        with self._lock:
            if self._busy(mission_id):
                raise LeaseHeld(f"mission {mission_id} is already running")

    def _store_budget(self, mission_id: str, budget: dict) -> None:
        """Write the budget through the lease fence. A lease another runtime holds is a conflict for the caller (LeaseHeld),
        not LeaseLost, which the API does not map."""
        try:
            self.store.set_budget(mission_id, budget)
        except LeaseLost:
            raise LeaseHeld(f"mission {mission_id} is being run by another runtime") from None

    def _run(self, runtime: Runtime, mission_id: str, program: Callable) -> None:
        # The run's checks may read a file this mission landed (prediction_quality.LANDED_ROOT), so the datasets folder is set
        # for the life of the run and reset after it, on this thread only.
        from prophet_agent.runtime import prediction_quality
        token = prediction_quality.LANDED_ROOT.set(self.datasets.root)
        try:
            self._run_parts(runtime, mission_id, program)
        finally:
            prediction_quality.LANDED_ROOT.reset(token)

    def _run_parts(self, runtime: Runtime, mission_id: str, program: Callable) -> None:
        try:
            while True:
                began = self._clock()
                runtime.run(mission_id, program)
                self._count_work(mission_id, self._clock() - began)
                program = self._next_part(mission_id) or self._after_pause(mission_id)
                if program is None:
                    return
                runtime = Runtime(self.store, owner=f"api-{uuid.uuid4().hex}")
        except (LeaseHeld, LeaseLost):
            return      # another runtime holds the mission now; it decides what happens next
        except Exception as exc:  # the runtime records its own failures; this guards against bugs in the service
            try:
                self.store.append_event(mission_id, "service.error", {"error": type(exc).__name__})
            except (LeaseHeld, LeaseLost):
                pass
        finally:
            from prophet_agent.api.side_agents import notify_completion
            notify_completion(self.store, mission_id)

    def _count_work(self, mission_id: str, seconds: float) -> None:
        """Add one part's working time to the run's total, which its time limit is measured against."""
        budget = dict(self.store.mission(mission_id)["budget"])
        budget["worked_s"] = round(float(budget.get("worked_s", 0)) + seconds, 3)
        self._store_budget(mission_id, budget)

    def _after_pause(self, mission_id: str) -> Callable | None:
        """Called by a worker whose run has stopped, just before it exits. A run that paused on a question releases the lease
        before it returns, so an answer recorded in that gap found this thread alive and was left to it: here the answer is
        resumed. Otherwise the worker retires. Both decisions are made under the lock that start() and answer() take, so an
        answer either lands before the decision (and is resumed here) or after it (and start() sees the worker retired).
        Returns the program to run next, or None after retiring."""
        me = threading.current_thread()
        with self._lock:
            mission = self.store.mission(mission_id)
            if mission["status"] == "waiting_user" and mission["cancel_requested"]:
                # A cancel arrived while the run was pausing. Nothing else will act on it, so it is closed here.
                self._close_unleased(mission_id)
            elif mission["status"] == "waiting_user" and not self.store.open_questions(mission_id):
                try:
                    return self._resume_program(mission)
                except PolicyRefused as exc:
                    self.store.append_event(mission_id, "mission.resume_refused", {"reason": str(exc)})
            if self._threads.get(mission_id) is me:
                self._exiting.add(mission_id)
        return None

    def _next_part(self, mission_id: str) -> Callable | None:
        """A durable mission keeps going by itself: when a part ends at a checkpoint and the mission may still start parts on
        its own (``auto_continue``, default AUTO_CONTINUE_PARTS), the next part starts here with the stored steps replayed.
        None when the mission is done, waiting for the person, cancelled, or out of automatic parts. The person can still
        Continue or Answer now at the checkpoint that follows the last automatic part."""
        mission = self.store.mission(mission_id)
        if mission["status"] not in RESUMABLE_AT_CHECKPOINT:
            return None
        if self._budget_spent_checkpoint(mission_id):
            # Owner's design (2026-11-27): a mission waits for the person when it cannot go on. A spent token budget is that case:
            # every part would be refused before any call, so the next part waits for the person to raise the budget or switch.
            self.store.append_event(mission_id, "mission.auto_continue_stopped",
                                    {"reason": "the token budget is used up; waiting for the person"})
            return None
        try:
            budget = self._sharing_budget(mission)
        except PolicyRefused as exc:
            self.store.append_event(mission_id, "mission.auto_continue_stopped", {"reason": str(exc)})
            return None
        used = int(budget.get("auto_continued", 0))
        limit = float(budget.get("answer_after_s") or 0)
        due = limit > 0 and float(budget.get("worked_s", 0)) >= limit - min(ANSWER_SLACK_S, limit / 2)
        if due and budget.get("answered_at_limit"):
            return None          # the answering part itself stopped (a model service fault): the person decides
        cap = budget.get("auto_continue", AUTO_CONTINUE_PARTS)
        if not due and cap is not None and used >= int(cap):
            return None
        done = self._checklist_done(mission_id)
        if used >= 1 and done <= int(budget.get("auto_progress", -1)):
            # The last part added nothing to the checklist. It is recorded, not a stop: the stop gate pivots to another
            # strategy inside the next part (owner: missions run without a boundary).
            self.store.append_event(mission_id, "mission.auto_continue_no_progress", {"checklist_done": done})
        if not self._wait_for_model_service(mission_id, used):
            return None
        budget["auto_progress"] = done
        budget["auto_continued"] = used + 1
        budget["segment"] = int(budget.get("segment", 0)) + 1
        self._top_up(mission_id, budget)
        budget["finish_now"] = due
        if due:
            budget["answered_at_limit"] = True
            self.store.append_event(mission_id, "mission.answer_at_limit", {"limit_s": limit,
                                                                            "worked_s": budget.get("worked_s")})
        self._store_budget(mission_id, budget)
        self.store.append_event(mission_id, "mission.auto_continue", {"part": budget["segment"] + 1,
                                                                      "automatic_parts_used": used + 1})
        return self._build_program(self.store.mission(mission_id))

    def _budget_refusal(self, mission_id: str, chosen: str | None) -> str | None:
        """The reason a continue cannot succeed yet: the newest checkpoint is a spent token budget and every model the next
        part could use is still over budget. None when a model is free, or when the checkpoint is for another cause."""
        if not self._budget_spent_checkpoint(mission_id):
            return None
        from prophet_agent.nim import transport
        try:
            chain = [chosen] if chosen else list(getattr(transport.shared_client(), "chain", None) or transport.DEFAULT_CHAIN)
        except NotConfigured:
            return None          # no planner to ask about; the route's own planner gate reports that
        gate = transport._budget_gate()
        reasons = [why for why in (gate(m) for m in chain) if why]
        if chain and len(reasons) == len(chain):
            return ("the token budget is still used up (" + "; ".join(reasons) + "). Raise it in Settings, "
                    "or continue on another model.")
        return None

    def _budget_choices(self, mission_id: str, status: str) -> list[dict]:
        """The choices for a checkpoint caused by a spent token budget, or [] for any other stop."""
        if status not in RESUMABLE_AT_CHECKPOINT or not self._budget_spent_checkpoint(mission_id):
            return []
        return [dict(choice) for choice in BUDGET_CHOICES]

    def _budget_spent_checkpoint(self, mission_id: str) -> bool:
        """True when the newest checkpoint was caused by a model budget that is used up (the transport's own words)."""
        last = next((e for e in reversed(self.store.events(mission_id)) if e["kind"] == "mission.checkpoint"), None)
        if last is None:
            return False
        payload = last.get("payload") or {}
        return payload.get("which") == "model_service" and "token budget used up" in str(payload.get("detail") or "")

    def _wait_for_model_service(self, mission_id: str, used: int) -> bool:
        """When the part ended because the language model service failed, wait before the next automatic part, so a short
        outage does not spend the automatic parts in seconds. False when the mission left its checkpoint meanwhile (the person
        continued, answered now or cancelled), so this thread starts nothing."""
        last = next((e for e in reversed(self.store.events(mission_id)) if e["kind"] == "mission.checkpoint"), None)
        if last is None or (last.get("payload") or {}).get("which") != "model_service" or self.model_service_wait_s <= 0:
            return True
        wait = min(self.model_service_wait_s * (2 ** used), MODEL_SERVICE_WAIT_MAX_S)
        payload = {"seconds": wait, "reason": "the language model service failed; waiting before trying again"}
        detail = (last.get("payload") or {}).get("detail")
        if isinstance(detail, str) and detail.strip():
            payload["detail"] = detail.strip()[:300]       # what the provider said (redacted at the checkpoint), so a wait is explained
        self.store.append_event(mission_id, "mission.auto_continue_waiting", payload)
        deadline = self._clock() + wait
        while (left := deadline - self._clock()) > 0:
            self._sleep(min(5.0, left))
            if self.store.mission(mission_id)["status"] not in RESUMABLE_AT_CHECKPOINT:
                return False
        return True

    def _checklist_done(self, mission_id: str) -> int:
        """Checklist items done at the latest progress event (0 when the mission has none)."""
        done = 0
        for ev in self.store.events(mission_id):
            if ev["kind"] == "mission.progress":
                done = int(ev["payload"].get("checklist_done", done))
        return done

    def cancel(self, mission_id: str) -> str:
        """Ask a mission to stop. A run that holds the mission (here, or in another process) stops at its next step and
        records the cancel itself; a mission that nothing holds (waiting for an answer, paused at a checkpoint, interrupted,
        or never started) is closed here.
        Returns the resulting state: cancelled, cancelling, or the status of a mission that is already finished."""
        mission = self.store.mission(mission_id)
        if not self.store.request_cancel(mission_id):
            return mission["status"]
        with self._lock:
            t = self._threads.get(mission_id)
            if t is not None and t.is_alive() and mission_id not in self._exiting:
                return "cancelling"
        return self._close_unleased(mission_id)

    def _close_unleased(self, mission_id: str) -> str:
        """Close an active mission that no runtime holds: its open questions and its status are cancelled in one transaction,
        so a runtime that takes the lease concurrently either comes before this write (and it is left alone) or after it.
        A lease held now, in any process, is left alone: its holder records the cancel at its next step. Never raises
        LeaseLost, because the write does not go through the lease fence."""
        now = time.time()
        with self.store._tx() as c:
            row = c.execute("SELECT status, lease_owner, lease_until FROM missions WHERE id=?", (mission_id,)).fetchone()
            if row is None:
                raise KeyError(mission_id)
            if row["status"] not in CANCELLABLE:
                return row["status"]
            if row["lease_owner"] is not None and row["lease_until"] > now:
                return "cancelling"
            c.execute("UPDATE questions SET status='cancelled' WHERE mission_id=? AND status='open'", (mission_id,))
            c.execute("UPDATE missions SET status='cancelled', updated=? WHERE id=?", (now, mission_id))
            self.store._emit(c, mission_id, "mission.status", {"status": "cancelled"})
        return "cancelled"

    def answer(self, question_id: str, answers: dict) -> str:
        """Record the answer and resume the mission it belongs to. Returns the mission id."""
        with self.store.lock:
            row = self.store.conn.execute("SELECT mission_id FROM questions WHERE id=?", (question_id,)).fetchone()
        if row is not None:
            # The notebook's provider rule is checked before the answer is recorded. A resume refused after the commit would
            # leave the answered mission waiting with nothing to resume it. Raises PolicyRefused, and nothing is written.
            self._sharing_budget(self.store.mission(row["mission_id"]))
        try:
            info = self.store.answer_question(question_id, answers)
        except LeaseLost:
            # This service still holds an old lease record for the mission, and another runtime holds it now: a conflict.
            raise LeaseHeld("the mission is being run by another runtime") from None
        mission_id = info["mission_id"]
        try:
            self.start(mission_id)
        except LeaseHeld:
            # Still being run: a worker here finishing its pause (it resumes the answer when it exits), or a runtime in another
            # process (its mark_waiting or its next replay of the question sees the answer). The answer is not lost.
            pass
        return mission_id

    def continue_mission(self, mission_id: str, model: str | None = None) -> None:
        """Carry a checkpointed mission into its next part. The stored steps replay. The lead has no tool-call cap.
        With a model, the next part plans on that model (for example when the chosen one's service keeps failing); the
        steps already done are kept and replay as stored. The notebook's provider rule applies to the new model.
        Raises ValueError unless the mission is at a checkpoint, LeaseHeld if it is already running, PolicyRefused."""
        mission = self.store.mission(mission_id)
        if mission["status"] not in RESUMABLE_AT_CHECKPOINT:
            raise ValueError("only a mission paused at a checkpoint can continue")
        self._refuse_if_running(mission_id)
        refusal = self._budget_refusal(mission_id, model or (mission["budget"] or {}).get("model"))
        if refusal:
            # Refused before a part starts, so the person is told why rather than given another checkpoint from the same budget.
            raise ValueError(refusal)
        if model is not None:
            nb = self._side_policy_notebook(mission)
            if nb:
                self._allowed_model(self.get_sharing(nb), model)
            mission = {**mission, "budget": {**mission["budget"], "model": model}}
        budget = self._sharing_budget(mission)
        budget["segment"] = int(budget.get("segment", 0)) + 1
        self._top_up(mission_id, budget)
        budget["finish_now"] = False
        budget["worked_s"] = 0             # the person asked for more work: the time limit starts again
        budget.pop("answered_at_limit", None)
        self._store_budget(mission_id, budget)
        self.store.clear_cancel(mission_id)
        self.start(mission_id)

    def answer_now(self, mission_id: str) -> None:
        """Stop gathering and write the best answer from the evidence so far (labelled partial). Only at a checkpoint."""
        mission = self.store.mission(mission_id)
        if mission["status"] not in RESUMABLE_AT_CHECKPOINT:
            raise ValueError("only a mission paused at a checkpoint can be answered now")
        self._refuse_if_running(mission_id)
        budget = self._sharing_budget(mission)
        budget["finish_now"] = True
        self._store_budget(mission_id, budget)
        self.store.clear_cancel(mission_id)
        self.start(mission_id)

    def wait(self, mission_id: str, timeout: float | None = None) -> None:
        t = self._threads.get(mission_id)
        if t is not None:
            t.join(timeout)

    def snapshot(self, mission_id: str, after_seq: int = 0, after_step: int | None = None) -> dict:
        """The mission as the console shows it. ``after_seq`` returns only the events newer than that seq. ``after_step``,
        when given, returns only the steps with a larger index; without it every step is returned, as before. Progress and
        the outcome read only the checkpoint and progress events, so a poll does not load the rest of the log."""
        mission = self.store.mission(mission_id)
        with self.store.lock:
            marks = self.store.conn.execute(
                "SELECT seq, kind, payload_json, ts FROM events WHERE mission_id=? AND kind IN (?,?) ORDER BY seq",
                (mission_id, "mission.progress", "mission.checkpoint")).fetchall()
        marked = [{"seq": r["seq"], "kind": r["kind"], "payload": json.loads(r["payload_json"]), "ts": r["ts"]} for r in marks]
        if after_step is None:
            steps = self.store.steps(mission_id)
        else:
            with self.store.lock:
                rows = self.store.conn.execute(
                    "SELECT idx, name, status, output_json FROM steps WHERE mission_id=? AND idx>? ORDER BY idx",
                    (mission_id, int(after_step))).fetchall()
            steps = [{"idx": r["idx"], "name": r["name"], "status": r["status"],
                      "output": (json.loads(r["output_json"]) or {}).get("v") if r["output_json"] else None} for r in rows]
        return {
            "id": mission_id,
            "goal": mission["goal"],
            "status": mission["status"],
            # A stop was asked for and the run may still be finishing its step; kept so a reload still says so.
            "cancel_requested": bool(mission.get("cancel_requested")),
            "budget": mission["budget"],
            "notebook_id": mission.get("notebook_id"),
            "seq": mission.get("seq"),
            "datasets": [self.datasets.get(d) for d in mission["budget"].get("dataset_ids", []) if self._has(d)],
            "answer": mission["answer"],
            # Text of the answer while it is still being written. Empty once the answer is stored.
            "draft": mission.get("draft_text") or None,
            # Named reasons a mission stopped short (plain words), with the planner's own text under developer.
            "outcome": outcome_for(mission["status"], mission["answer"], mission["budget"], marked),
            # The latest status line the runtime wrote: where the work stands, for the console's progress line.
            "progress": next((e["payload"] for e in reversed(marked) if e["kind"] == "mission.progress"), None),
            "events": self.store.events(mission_id, after_seq),
            "steps": steps,
            "questions": self.store.open_questions(mission_id),
            "answered_questions": self.store.answered_questions(mission_id),
            # The choices offered when the checkpoint is a spent token budget; empty otherwise.
            "budget_choices": self._budget_choices(mission_id, mission["status"]),
        }

    def _has(self, dataset_id: str) -> bool:
        try:
            self.datasets.get(dataset_id)
            return True
        except KeyError:
            return False

    def archive(self, mission_id: str, archived: bool = True) -> None:
        """Hide a finished quick forecast from the sidebar. Nothing is deleted; a running one cannot be hidden. As cancel
        does, a live lease held by a runtime refuses the change even when the status is final (the runtime is still writing)."""
        with self.store._tx() as c:
            row = c.execute("SELECT status, lease_owner, lease_until FROM missions WHERE id=? AND notebook_id IS NULL",
                            (mission_id,)).fetchone()
            if row is None:
                raise KeyError(mission_id)
            if row["status"] in ("created", "running", "waiting_user"):
                raise ValueError("this forecast is still running; stop it first")
            if row["lease_owner"] is not None and row["lease_until"] > time.time():
                raise ValueError("this forecast is still running; stop it first")
            c.execute("UPDATE missions SET archived=? WHERE id=?", (1 if archived else 0, mission_id))

    def list(self, limit: int = 20, offset: int = 0) -> list[dict]:
        with self.store.lock:
            rows = self.store.conn.execute(
                "SELECT id, goal, COALESCE(title, goal) AS title, status, created, updated, pinned FROM missions "
                f"WHERE notebook_id IS NULL AND archived=0 AND NOT {TEMPORARY_SQL} "
                "ORDER BY pinned DESC, created DESC, id LIMIT ? OFFSET ?", (int(limit), int(offset))).fetchall()
        return [{**dict(r), "pinned": bool(r["pinned"])} for r in rows]

    def sweep_temporary(self, now: float | None = None) -> list[str]:
        """Delete temporary chats that ended more than TEMPORARY_HOURS ago (by their last update), as the person's own
        delete would. A running or paused one is kept: it may still be waiting for the person. Returns the ids deleted."""
        cutoff = (now if now is not None else time.time()) - TEMPORARY_HOURS * 3600
        with self.store.lock:
            ids = [r["id"] for r in self.store.conn.execute(
                f"SELECT id FROM missions WHERE notebook_id IS NULL AND {TEMPORARY_SQL} AND updated < ? AND status IN "
                f"({','.join('?' * len(TEMPORARY_ENDED))})", (cutoff, *TEMPORARY_ENDED)).fetchall()]
        gone = []
        for mid in ids:
            try:
                self.delete(mid)
                gone.append(mid)
            except (KeyError, ValueError):
                continue                       # deleted meanwhile, or picked up again by a runtime
        return gone
