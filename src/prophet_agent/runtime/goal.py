"""Goal loop: plan, act with a tool, ask the user or delegate, then evaluate against the goal.

Motivation vs Logic
Motivation: a forecasting request is open-ended. The agent must decide the next action, use tools (including TimesFM),
know when the goal is met or cannot be met, and stop rather than spin when it is stuck. A fixed step cap that ends the
run with "reached its limit" is not a stop condition the person chose; it throws away a session that was still making
progress. So the loop never ends at a cap: it checkpoints, and the person continues or asks for the answer now.

Logic: each step has durable parts: plan (model chooses an action), act (tool call, question, or a delegated sub-agent),
then evaluate when the plan is finish. Every model call lives inside ``ctx.step`` so a resumed run reads the stored
decision. Observations are rebuilt from those stored outputs, so the planner sees the same history after a crash.

Context. The planner sees a memo of earlier steps plus the observations since the memo. When the uncompacted observations
outgrow ``VIEW_CHARS``, the older ones are folded into the memo by a durable ``compact:*`` step (the writer's free-text
call), and the newest ``KEEP_RECENT`` stay verbatim. The memo's text is stable between compactions, so the head of every
prompt (instructions, tool list, goal, memo) is byte-identical from one step to the next, which lets the provider's prefix
cache reuse it. The full history is kept for grounding and stall detection; only the view is compacted.

Sub-agents. ``delegate`` runs a nested loop with its own history, its own memo and a task-scoped tool list. The parent
gets back only the sub-agent's report (status, answer, reason). The sub-agent's evidence is kept on the parent
observation so the parent's figures can be grounded against it. A sub-agent cannot delegate again (depth 1).

Stall detection looks at the last ``stall_window`` tool actions: if they are identical, further iterations will not
change the outcome, so the loop stops with the best answer it has.
"""
from __future__ import annotations

import contextlib

import functools
import hashlib
import io
import json
import math
import logging
import re
from urllib.parse import urlsplit
import time
import tokenize
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Protocol, Sequence

from prophet_agent import prompts
from prophet_agent.nim.errors import TOOL_ERROR_CHARS, Exhausted, NimError, NotConfigured, redact
from prophet_agent.nim.transport import BUDGET_S, DEFAULT_CHAIN, preview_text

from . import contracts
from . import prediction_quality
from .code_sections import code_sections as _code_sections  # the name tests patch (test_evaluator_settled)
from . import driver_quality
from . import grounding
from .grounding import snap, snap_note, unverified
from . import a2a, agents, answer_facts, carry
from .agent_sessions import SessionConflict
from . import impact_map, lanes, names, research_plan
from prophet_agent.research import driver_families
from . import claims as claim_checks
from . import claim_check, impact_map
from .questions import QUESTIONS_SCHEMA, expected_shape, repair_questions, validate_for_goal
from .runner import READ_ONLY, UNCHARGED, ArgumentRejected, BudgetExceeded, Cancelled, Ctx, Paused, ReplayDiverged, Tool
from .store import LeaseLost, OutcomeUnknown, canonical

from prophet_agent.sandbox.runner import OUT_DIR, SANDBOX_ROOT
from prophet_agent.tools.sandbox_tool import stand_in_reason

log = logging.getLogger(__name__)

CONCLUSION_CHARS = 12_000
PLAN_TOKENS = 6_144          # one reply: a full conclusion with figures runs to about 2.3 characters a token, and one cut off is written twice

# BTC and ELECTION, 2026-12-22: with the research back, the lead sent agents to fetch earlier reports or write the "final synthesis".
# The lead already holds every report, so those rounds added nothing.
NEW_WORK = ("New things to find out or check, one each. A sub-agent sees only its own brief. Those listed together work side "
            "by side, so another's report cannot be read until that one has finished. If one must build on earlier work, give "
            "the ids of the agents whose reports it should read. Bringing the reports together into the final view is your work.")

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["action", "rationale"],
    "additionalProperties": False,
    "properties": {
        "action": {"type": "string", "enum": ["call_tool", "ask_user", "delegate", "lanes", "finish"]},
        "tool": {"type": "string", "minLength": 1},
        "args": {"type": "object"},
        "questions": QUESTIONS_SCHEMA["properties"]["questions"],
        "if_wrong": {"type": "string", "maxLength": 400, "description": "With ask_user: what would change in the answer if you "
                     "guessed wrong, and why the evidence cannot settle it."},
        "task": {"type": "string", "maxLength": 1200},
        "name": {"type": "string", "maxLength": 60},
        "tools": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
        "agent_type": {"type": "string", "enum": sorted(agents.TYPES)},
        "deliverable": {"type": "string", "maxLength": 600},
        "constraints": {"type": "string", "maxLength": 600},
        **a2a.BRIEF_FIELDS,
        "resume": {"type": "string", "maxLength": 12,
                    "description": "Exact ID of an earlier existing sub-agent whose work should continue: a1 for one in this turn, "
                                   "t2.a1 for one an earlier turn of this notebook lists. For new work, omit this field or use an empty string. Put a readable label in name, never in resume."},
        "tasks": {"type": "array", "maxItems": agents.MAX_PARALLEL, "description": NEW_WORK, "items": {
            "type": "object", "required": ["task"], "additionalProperties": False,
            "properties": {"task": {"type": "string", "maxLength": 1200},
                           "name": {"type": "string", "maxLength": 60},
                           "agent_type": {"type": "string", "enum": sorted(agents.TYPES)},
                           "deliverable": {"type": "string", "maxLength": 600},
                           "constraints": {"type": "string", "maxLength": 600},
                           **a2a.BRIEF_FIELDS,
                           "tools": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
                           "resume": {"type": "string", "maxLength": 12,
                                       "description": "Exact ID of an earlier existing sub-agent whose work should continue: a1 in this turn, t2.a1 "
                                                      "from an earlier turn of this notebook. For a new child task, omit this field or use an empty string. Put its readable label in name, not resume."}}}},
        "lanes": {"type": "array", "minItems": 1, "maxItems": lanes.MAX_LANES, "description": NEW_WORK, "items": {
            "type": "object", "required": ["task"], "additionalProperties": False,
            "properties": {"name": {"type": "string", "maxLength": 60},
                           "task": {"type": "string", "maxLength": 1200},
                           "agent_type": {"type": "string", "enum": sorted(agents.TYPES)},
                           "deliverable": {"type": "string", "maxLength": 600},
                           "constraints": {"type": "string", "maxLength": 600},
                           **a2a.BRIEF_FIELDS,
                           "tools": {"type": "array", "items": {"type": "string"}, "maxItems": 12}}}},
        "rationale": {"type": "string", "maxLength": 400,
                      "description": "Why this step, in a sentence or two. With finish, the report itself goes in conclusion."},
        # Missions HOUSING and GOLD (2026-12-22): the lead put its conclusion in the rationale, which is cut at 400 characters
        # ("The key drivers most likely to move gold are"), and the writer never saw which forces it had weighed, or how.
        "conclusion": {"type": "string", "maxLength": CONCLUSION_CHARS,
                       "description": "With finish: what you conclude, for the writer to work from. The answer, how the main forces "
                                      "add up and which carries most weight, the evidence against, how sure you are, what is missing."},
        "estimates": {"type": "array", "maxItems": 12, "items": {
            "type": "object", "required": ["what", "low", "central", "high", "basis"], "additionalProperties": False,
            "properties": {"what": {"type": "string", "maxLength": 200}, "low": {"type": "number"}, "central": {"type": "number"},
                           "high": {"type": "number"}, "unit": {"type": "string", "maxLength": 40},
                           "basis": {"type": "string", "maxLength": 600}}},
            "description": "With finish: ranges that are your own judgement because no tool could compute them. Each is recorded and "
                           "shown as judgement. Never a published or measured figure, which needs its source."},
    },
    # A call_tool plan names the tool and its arguments. Without this a plan with no tool passed the check, ran nothing and
    # stalled the mission (seen live: Matilda sent three such plans in a row on the electricity scenario).
    # Panel rounds of 2026-11-29: 2,638 planner replies were refused for "'tool' is a required property"; every one named
    # the tool under "name" (a field the schema already allows, for a sub-agent's name). A call_tool plan may name its tool
    # either way; as_question_action moves "name" to "tool" before anything reads it.
    "allOf": [{"if": {"properties": {"action": {"const": "call_tool"}}, "required": ["action"]},
               "then": {"required": ["args"], "anyOf": [{"required": ["tool"]}, {"required": ["name"]}]}},
              {"if": {"properties": {"action": {"const": "lanes"}}, "required": ["action"]},
               "then": {"required": ["lanes"]}},
              # Asked again on the same messages (2026-12-22), the 550B left the conclusion blank in 5 of 6 finishes while it was
              # optional and in none of 10 when a finish without one is sent back.
              {"if": {"properties": {"action": {"const": "finish"}}, "required": ["action"]},
               "then": {"required": ["conclusion"], "properties": {"conclusion": {"minLength": 1}}}}],
}

EVAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["verdict", "reason"],
    "additionalProperties": False,
    "properties": {
        "verdict": {"type": "string", "enum": ["met", "not_met", "impossible"]},
        "reason": {"type": "string", "maxLength": 400},
        "answer": {"type": "string", "maxLength": 4000},
        "questions": QUESTIONS_SCHEMA["properties"]["questions"],
    },
}

# Round 3, A5-05: a sub-agent's final verdict also carries its findings and the figures it printed. Optional, so a model that
# leaves them out still gets a valid verdict; the sourcing of each figure is checked in code, not taken from the model.
# Round 20261204-175336: with the findings optional, 1 of 20 sub-agents that fell short listed any (3 of 23 in all); the key is required
# now, an empty list stays valid for a lane that established nothing.
SUB_EVAL_SCHEMA: dict[str, Any] = {
    **EVAL_SCHEMA,
    "required": [*EVAL_SCHEMA["required"], "findings"],
    "properties": {
        **EVAL_SCHEMA["properties"],
        "findings": {"type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 300}},
        "criteria": a2a.CRITERIA_SCHEMA,        # Mission 17: each done-when id marked, with the steps that show it
        # Mission 16: a not_met verdict names the one call that could still close the gap (see _untried_step).
        "untried_step": {"type": "object", "additionalProperties": False, "required": ["tool", "what"],
                         "properties": {"tool": {"type": "string", "maxLength": 60},
                                        "what": {"type": "string", "maxLength": 300}}},
        "figures": {"type": "array", "maxItems": 20, "items": {
            "type": "object", "required": ["name", "value"], "additionalProperties": False,
            "properties": {"name": {"type": "string", "maxLength": 120}, "value": {"type": "string", "maxLength": 60}}}},
    },
}
SUB_EVAL_SCHEMA = lanes.extend_sub_schema(SUB_EVAL_SCHEMA)    # dated figures and contrary evidence (lane digest)

TYPED_GAPS_FROM = 17       # the first evaluator prompt version that names its gaps
GAP_KINDS = ("check", "result", "answer", "evidence")
GAPS_SCHEMA: dict[str, Any] = {"type": "array", "maxItems": 6, "items": {
    "type": "object", "additionalProperties": False, "required": ["kind", "refers_to"],
    "properties": {"kind": {"type": "string", "enum": list(GAP_KINDS)},
                   "refers_to": {"type": "string", "maxLength": 80},
                   "detail": {"type": "string", "maxLength": 300}}}}


def evaluator_names_gaps(version: str | None = None) -> bool:
    """Whether the evaluator prompt in use (or ``version``) returns typed gaps."""
    m = re.search(r"\.v(\d+)$", version or prompts.CURRENT["evaluator"])
    return bool(m) and int(m.group(1)) >= TYPED_GAPS_FROM


def eval_schema_for(version: str | None = None) -> dict[str, Any]:
    """The lead's judgement schema for an evaluator prompt version: from v17 it carries the optional typed gaps, so a model that
    leaves them out still gets a valid verdict and its refusal is judged as prose, as before."""
    if not evaluator_names_gaps(version):
        return EVAL_SCHEMA
    return {**EVAL_SCHEMA, "properties": {**EVAL_SCHEMA["properties"], "gaps": GAPS_SCHEMA}}


def drop_settled_gaps(verdict: dict, settled: set[str]) -> tuple[dict, list[dict]]:
    """A not_met verdict with its gaps that refer to a settled check taken out, and the gaps taken out.

    Architecture review of 2026-12-12, epic 3: the evaluator contradicted checks that had passed (round 20261212-174739 AURATE
    refused a range answer_ranges_match_pack had passed), and four prose overrides matched its wording to undo that. A typed
    gap names what it refers to, so code can tell a demand a check already settled from one no check owns. When every gap
    refers to a settled check, the refusal does not stand. A refusal with no gaps is left as it is."""
    gaps = verdict.get("gaps") if isinstance(verdict, dict) else None
    if not isinstance(gaps, list) or not gaps or verdict.get("verdict") != "not_met":
        return verdict, []
    key = lambda g: str(g.get("refers_to") or "").strip().strip("`'\"").lower() if isinstance(g, dict) else ""
    names = {n.lower() for n in settled}
    dropped = [g for g in gaps if key(g) in names]
    kept = [g for g in gaps if key(g) not in names]
    if not dropped:
        return verdict, []
    if kept:
        return {**verdict, "gaps": kept}, dropped
    return ({"verdict": "met", "answer": "", "gaps": [],
             "reason": ("every gap the evaluator named is a check that passed on the written answer: "
                        + ", ".join(sorted({key(g) for g in dropped})))[:400]}, dropped)


def sub_eval_schema(cfg: "GoalConfig") -> dict[str, Any]:
    """The sub-agent judgement schema. With done-when criteria from the lead, marking them is required: panel round
    20261206-180816, 19 of 19 met agents with lead-set criteria returned none, so every report read incomplete and the lead
    could not tell what each lane had established. The marks still count only where the agent's own steps show them."""
    if not cfg.done_when:
        return SUB_EVAL_SCHEMA
    criteria = {**a2a.CRITERIA_SCHEMA, "minItems": len(cfg.done_when)}
    return {**SUB_EVAL_SCHEMA, "required": [*SUB_EVAL_SCHEMA["required"], "criteria"],
            "properties": {**SUB_EVAL_SCHEMA["properties"], "criteria": criteria}}


OBS_CHARS = 4000          # one observation, as the planner sees it
VIEW_CHARS = 32000        # uncompacted observations shown before the older ones fold into the memo
KEEP_RECENT = 6           # newest observations never compacted
MIN_FOLD = 3              # older observations folded per compaction, unless the view is far over its limit
HARD_VIEW_FACTOR = 2.5    # the view may grow to this many times VIEW_CHARS before a smaller fold is forced
MEMORY_CHARS = 20000       # hard cap on the memo; a memo over this is cut and says so
ASKS_KEEP_CHARS = 2000    # head of the memo (the ASKS section) that a cut to fit never removes
EXTERNAL_GOAL = re.compile(r"\b(?:wti|brent|crude|oil|gas|gold|silver|copper|commodit\w*|fx|forex|exchange rate|usd|eur|gbp|jpy|aud|"
                           r"stock|equit\w*|share price|s&p|nasdaq|index|yield|bond|treasur\w*|bitcoin|btc|crypto\w*|spot price|"
                           r"interest rate|inflation|cpi|unemployment|gdp|retail|prices?|electricity|energy|weather|"
                           r"rainfall|temperature|tariffs?|housing|tourism|passengers|traffic|footfall|"
                           r"pm2\.?5|pm10|particulates?|pollution|smog|air quality)\b", re.I)
# Method words, and the plain ways a person asks about the future (round 5, live business users: "what should I expect for
# next month?", "what will crude cost on average next month?" matched nothing, so those missions ran with no forecast
# checklist, no horizon check and no baseline gate, and one finished "verified" without a backtest).
# 2026-12-23: a bare "demand" or "budget for" is not a question about the future ("project budget ... demand on council staff" was
# a forecast with no research plan). "demand" counts only with a forward phrase ("next", "what will"); "next 3" needs a unit.
FORECAST_GOAL = re.compile(
    r"forecast|predict|projection|project(?:ed)? (?:the|next)|outlook"
    r"|\bnext \d+ (?:few |couple of )?(?:days?|weeks?|months?|quarters?|years?|seasons?|periods?|steps?)\b"
    r"|\bnext (?:few |couple of )?(?:days?|weeks?|months?|quarters?|years?|season|period)\b|\bnext month'?s\b"
    r"|\b(?:coming|upcoming|following) (?:days?|weeks?|months?|quarters?|year)\b"
    r"|\bwhat (?:will|would|should (?:i|we) expect|can (?:i|we) expect)\b|\bhow (?:much|many) will\b"
    r"|\bexpect (?:for|in|over|by|during) (?:the )?(?:next|coming|this)\b|\bgoing forward\b", re.I)
FILES_GOAL = re.compile(r"\b(?:chart|graph|plot|workbook|spreadsheet|xlsx|docx|pdf|png|svg|report|deliverable)s?\b", re.I)
MAX_CORRECTIONS = 2       # times an answer with unmatched figures goes back to gather before it is repaired
DONE_WHEN = ("the evaluator judges the goal met", "the deterministic checks pass on the evidence "
             "(data inspected, forecast compared with baselines, forecast health repaired, deliverables present)",
             "every figure in the answer traces to a tool result")
MUST_NOT_CHANGE = ("synthetic or expected numbers are never presented as observed", "the 15 percent improvement bar is not moved")
STOP_REASONS = {"met": "done_verified", "partial": "partial_unverified", "impossible": "impossible", "stalled": "stalled",
                "checkpoint": "budget_part_spent"}
MAX_CONTRACT_BLOCKS = 5    # times a failed deterministic check may send a finished answer back before it leaves as partial
# Owner, 2026-11-27: complex missions ended partial while the work was still moving. A block repeats only while the failing
# checks change; the same failing set on consecutive blocks means the repairs are not landing (CRITIC's stop rule: unchanged
# across two corrections), and the answer leaves as partial then, or at MAX_CONTRACT_BLOCKS.
SAME_BLOCKS_TO_STOP = 2
MAX_PIVOTS = 2             # stalls after the rescue that turn into a change of strategy before the run is written up
REPAIR_CALLS = 8          # one extra allowance, granted once, when a blocked answer meets a spent tool budget (2026-11-22)
# Panel round 10 (EPL): the request said "Ask me which clubs to keep", and four of the planner's questions were refused for
# lacking a "high-risk:" rationale. A request that asks to be asked is the person's own decision that the question is worth it.
ASKED_TO_ASK = re.compile(r"\bask me\b|\bcheck with me\b|\bconfirm with me\b", re.I)
CLAIM_REWRITES = 2       # composer rewrites for an answer claim the stored output does not support
MAX_REJECTED_FINISHES = 5  # finishes the evaluator may reject in a row before the work is written up as it stands
PIVOT_AFTER_REJECTIONS = 3  # rejections in a row that first turn into a change of strategy
# Decision R1 (the person, 2026-11-22): no fixed number of questions. A question reaches the person only when the planner
# declares it high-risk and says how a wrong guess changes the numbers; anything else the agent decides and states as an
# assumption. Replaces MAX_ASKS = 8, which was set after a mission asked 109 low-value questions (mission 0c7432c7).
# Since planner.v45 the plan says so in its own field, if_wrong; the two patterns below only let a mission stored before then
# replay as it ran.
HIGH_RISK = re.compile(r"\bhigh[- ]risk\b\s*[:,-]?\s*(.{20,})", re.I | re.S)


def as_question_action(plan: dict) -> dict:
    """A plan that calls a tool named ask_user with questions is the ask_user action it means; one named finish is finish.

    Motivation: panel round 4 (EPL, 2026-11-27), the planner sent action call_tool with tool ask_user three times; each got
    "unknown tool 'ask_user'" and the run stalled on the repeat. The questions and rationale are kept as written.
    """
    if plan.get("action") == "call_tool" and not plan.get("tool") and isinstance(plan.get("name"), str) and plan["name"]:
        plan = {**{k: v for k, v in plan.items() if k != "name"}, "tool": plan["name"]}
    if plan.get("action") == "call_tool" and isinstance(plan.get("args"), dict):
        # Qwen3 on Ollama and vLLM copied the plan's own "tool" (and sometimes a second "args") into the arguments, and every
        # call was refused with "unknown arguments ['tool']" until the run stalled (measured 2026-12-04, 18 refusals in one
        # mission). Keep the arguments the tool takes: unwrap an args-in-args, and drop a "tool" that only repeats the name.
        inner = dict(plan["args"])
        for wrap in ("args", "kwargs", "arguments"):          # a wrapper key around the real arguments, nothing else beside it
            if isinstance(inner.get(wrap), dict) and set(inner) <= {wrap, "tool", "name"}:
                inner = dict(inner[wrap])
                break
        if isinstance(inner.get("tool"), str) and inner["tool"] == plan.get("tool"):
            inner.pop("tool")
        if inner != plan["args"]:
            plan = {**plan, "args": inner}
    args = plan.get("args") if isinstance(plan.get("args"), dict) else {}
    # Round 7 (CO2): the planner also sent finish as a tool call; "unknown tool 'finish'" repeated until the run stalled.
    if plan.get("action") == "call_tool" and plan.get("tool") == "finish":
        return {**{k: v for k, v in plan.items() if k not in ("tool", "args")}, "action": "finish",
                "rationale": plan.get("rationale") or str(args.get("rationale") or ""),
                **({"estimates": e} if isinstance(e := plan.get("estimates") or args.get("estimates"), list) else {}),
                **({"conclusion": c[:CONCLUSION_CHARS]} if isinstance(c := plan.get("conclusion") or args.get("conclusion"), str) else {})}
    if plan.get("action") == "call_tool" and plan.get("tool") == "ask_user" and "questions" in args:
        return {**{k: v for k, v in plan.items() if k not in ("tool", "args")}, "action": "ask_user",
                "questions": args["questions"]}
    return plan


SUB_STEPS = 14           # default step budget of a delegated sub-agent
BRANCH_BLOCK = 100_000    # step numbers reserved per plan step for parallel sub-agents, and per agent within it
BRANCH_STRIDE = 20_000
# The horizon a goal asks for: "next 20 trading days", "60 days ahead", "horizon of 12 periods" (digits only). Units are
# read as written; converting them to the series' own periods needs the series step (see horizon_checks).
HORIZON_REQUEST = re.compile(
    r"\b(?:next|horizon of|ahead)\s+(\d{1,4})[\s-]*(trading\s+days?|business\s+days?|days?|weeks?|months?|quarters?|years?"
    r"|periods?|steps?)\b"
    r"|\b(\d{1,4})[\s-]+(trading\s+days?|business\s+days?|days?|weeks?|months?|quarters?|years?|periods?|steps?)\s+"
    r"(?:ahead|horizon)\b", re.I)
ONE_UNIT_REQUEST = re.compile(r"\b(?:over|for|during|within)\s+the\s+(?:next|coming)\s+(year|quarter|week)\b", re.I)
# How old the data may be before a forecast "from now" needs a newer source: a release is normally out within these many days.
CURRENT_DATA_DAYS = {"monthly": 150, "quarterly": 270, "yearly": 640, "short": 30}
HORIZON_LABELS = {"period": "periods", "trading_day": "trading days", "day": "days", "week": "weeks", "month": "months",
                  "quarter": "quarters", "year": "years"}
UNIT_DAYS = {"day": 1.0, "trading_day": 7.0 / 5, "week": 7.0, "month": 365.25 / 12, "quarter": 365.25 / 4, "year": 365.25}
SERIES_STEPS = {"daily": 1.0, "day": 1.0, "weekly": 7.0, "week": 7.0, "monthly": 365.25 / 12, "quarterly": 365.25 / 4,
                "yearly": 365.25, "annual": 365.25}
CALENDAR_STEPS = frozenset({"monthly", "quarterly", "yearly", "annual"})   # periods that follow the calendar, not a fixed length
STEP_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*days?(?:\s+00:00:00)?")         # the profile's text for a regular step: "7 days 00:00:00"


@dataclass
class GoalConfig:
    max_iterations: int = 200         # steps in one part of the work; the part ends in a checkpoint
    stall_window: int = 3
    tool_budget: int | None = None    # tool calls allowed in total; the planner is told how many are left
    finish_now: bool = False          # the person asked for the best answer so far, not more work
    depth: int = 0                    # 0 for the goal, 1 for a delegated sub-agent (which cannot delegate)
    sub_steps: int = SUB_STEPS
    segment: int = 0                  # which part of the work this run is: 0 first, 1 after one Continue, ...
    start: int = 0                    # first step index this call runs; a sub-agent's continuation starts after its first part
    view_chars: int = VIEW_CHARS      # uncompacted observations the planner sees before older ones fold into memory
    keep_recent: int = KEEP_RECENT    # newest observations that are never folded
    memory_chars: int = MEMORY_CHARS  # cap on the folded memory
    tag: str = ""                     # names this loop's steps: "d0" for the goal, "d1.a2" for sub-agent a2
    auto_delegate: bool = True        # the harness starts panel analysts or a repair analyst itself (see _harness_plan)
    lane: str = ""                    # this loop's lane id when it runs as a research lane: it reads the board before each plan
    lane_workers: int = lanes.DEFAULT_WORKERS   # lanes that run at once in a fan-out
    selections: tuple[dict, ...] = ()          # explicit capability snapshots, captured before mission creation
    plan_first: bool = False          # the person asked to see and approve a plan before the first tool runs (opt-in)
    collaboration: bool = True              # persisted protocol version gates inbox steps on replay
    agent_scope: str = "main"
    done_when: tuple[str, ...] = ()         # Mission 17: a sub-agent's done-when criteria, from its brief (runtime/a2a.py)
    report_document: bool = True           # write report.docx and report.pdf from the final answer (artifacts/report_content.py)
    research_plan: bool = False              # one stored model decision on what the question turns on (runtime/research_plan.py)
    reader_review: bool = False             # the first accepted answer is read once by a critic, whose objections the lead answers
    orchestrate: bool = False                # /agents requires a planned fan-out before ordinary work
    child_segments: int | None = None       # explicit cap only; productive children otherwise keep checkpointing
    earlier_runs: tuple = ()                # a sub-agent's: (run id, output paths) the lead had when it started, for mounting

    @property
    def end(self) -> int:
        """The step index at which this part ends (exclusive). Earlier parts replay from the ledger."""
        return self.max_iterations * (self.segment + 1)


@dataclass
class Memo:
    """What the planner remembers of the steps it no longer sees verbatim. ``covered`` counts history items folded in."""
    text: str = ""
    covered: int = 0


class Brain(Protocol):
    def decide(self, messages: list[dict], schema: dict, name: str) -> dict: ...

    # Optional: ``write(messages) -> str`` returns free text. The final answer is written through it when present,
    # because a schema-bound reply loses its line breaks. Compaction also uses it; without it, older steps are cut.


@dataclass
class Trace:
    observations: list[dict] = field(default_factory=list)


NO_SOURCE = " [no source]"


def _marked(text: Any, bad: Any) -> Any:
    """A sub-agent's text with each figure no tool printed marked where it stands.

    EVSHARE (2026-12-23): a lane wrote "44.5%" without printing it. The lead was sent the text with a separate list of unsourced
    figures, quoted the figure in four drafts, and the finished answer was held back for it."""
    if not isinstance(text, str) or not isinstance(bad, list):
        return text
    for fig in sorted({str(f) for f in bad if any(c.isdigit() for c in str(f))}, key=len, reverse=True):
        text = re.sub(rf"(?<![\w.,]){re.escape(fig)}(?![\w%]|[.,]\d)(?!{re.escape(NO_SOURCE)})", lambda m: m.group(0) + NO_SOURCE, text)
    return text


PRINTED_CHARS = 1500      # of each printed output shown to the lead beside a trimmed report
PRINTED_SHOWN = 2


def _printed_instead(evidence: list, removed: list[str]) -> str:
    """What a sub-agent's calls did print about the rows taken out of its report; "" when nothing was printed.

    Motivation (panel round 20270101-010427, S&P): the trimming removed rows the sub-agent had mistyped, and the lead, left
    without the real values, wrote that rules which had run were never tested. The outputs naming most of the removed rows
    are shown, newest first among equals, each cut to its end where the summaries are printed."""
    labels = []
    for line in removed:
        if line.lstrip().startswith("|"):
            cells = (c.strip().strip("*") for c in line.strip().strip("|").split("|"))
            label = next((c for c in cells if re.search(r"[A-Za-z]{2}", c)), "")
            if label and label.lower() not in labels:
                labels.append(label.lower())
    found = []
    for order, h in enumerate(evidence):
        result = h.get("result") if isinstance(h, dict) and h.get("kind") == "tool" else None
        if not isinstance(result, dict):
            continue
        if h.get("tool") == "sandbox_python":
            text = str(result.get("stdout") or "").strip()
        elif isinstance(result.get("columns"), list) and isinstance(result.get("first_rows"), list):
            rows = [result["columns"], *(r for r in result["first_rows"] if isinstance(r, list))]
            text = "\n".join(", ".join(str(c) for c in r) for r in rows)
        else:
            continue
        score = sum(1 for label in labels if label in text.lower())
        if text and (score or not labels):
            found.append((score, order, text))
    shown = []
    for _, _, text in sorted(found, reverse=True)[:PRINTED_SHOWN]:
        shown.append(text if len(text) <= PRINTED_CHARS else text[-PRINTED_CHARS:].partition("\n")[2])
    return ("\n\nPrinted by this sub-agent's calls (use these values, not the removed lines):\n" + "\n---\n".join(shown)
            if shown else "")


def _removed_lines(written: str, kept: str) -> list[str]:
    left = set(kept.split("\n"))
    return [line for line in written.split("\n") if line not in left]


def _never_succeeded(evidence: list) -> str:
    """The tools this sub-agent called and never got a result from, as a note for its report; "" when there are none.

    Motivation (panel round 20270101-010427, GOLD): a report said forecast_report had "completed successfully" and built
    the pack after three failed calls. The lead searched for the files and stalled."""
    calls: dict[str, list[str]] = {}
    for h in evidence:
        if not (isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded") and "repeat_of" not in h):
            continue
        result = h.get("result")
        failed = h.get("error") or (isinstance(result, dict) and result.get("ok") is False
                                    and (result.get("error") or result.get("stderr_tail") or "it returned no result"))
        calls.setdefault(str(h.get("tool")), []).append(" ".join(str(failed).split())[:160] if failed else "")
    dead = [(tool, errors) for tool, errors in calls.items() if errors and all(errors)]
    return "".join(f"\n\n[From the run record: every call this sub-agent made to {tool} failed ({len(errors)} "
                   f"call{'s' if len(errors) > 1 else ''}; last error: {errors[-1]}). No result of {tool} exists for this "
                   "report.]" for tool, errors in dead[:4])


_NAMED_FILE = re.compile(r"(?<![\w/.-])(?:out/)?([A-Za-z0-9_][\w-]*\.(?:png|svg|csv|xlsx|docx|pdf|json))\b")
_MAKES = re.compile(r"\b(?:output|produce|save|write|create|export|deliver)s?\b|\bdeliverables?\b", re.I)
_READS = re.compile(r"\b(?:from|reads?|reading|uses?|using|loads?|existing|saved|completed|inspect|open)\b", re.I)
_SAVED_TO_OUT = re.compile(r"\b(?:saved|written)\s+(?:to|under|in)\s+out\b", re.I)


def _asked_for(task: str) -> list[str]:
    """The file names a task asks its sub-agent to make: after a verb of making, or followed by "saved to out/". A file the
    task reads from is not one."""
    asked: list[str] = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", str(task)):
        for m in _NAMED_FILE.finditer(sentence):
            before = sentence[:m.start()]
            made = max((v.start() for v in _MAKES.finditer(before)), default=-1)
            read = max((v.start() for v in _READS.finditer(before)), default=-1)
            if made > read or (read < 0 and _SAVED_TO_OUT.search(sentence[m.end():])):
                asked.append(m.group(1))
    return list(dict.fromkeys(asked))


def _files_made(items: list) -> set[str]:
    made: set[str] = set()
    for h in items:
        if not isinstance(h, dict):
            continue
        if h.get("kind") == "subagent":
            made |= _files_made(h.get("evidence") or [])
        elif h.get("kind") == "tool" and isinstance(result := h.get("result"), dict):
            listed = [result.get(k) for k in ("outputs", "files", "manifest", "saved", "file", "path", "deliverables")]
            made.update(_NAMED_FILE.findall(json.dumps(listed, default=str)))
    return made


def _asked_not_made(task: str, evidence: list) -> str:
    """The files the task asked for that no call made, as a note for the sub-agent's report; "" when there are none.

    Motivation (panel round 20270101-101614, EPL): a report spoke of a finished projection and its chart; the calls that
    would have written them had failed, and the lead repeated it."""
    gone = [name for name in _asked_for(task) if name not in _files_made(evidence)][:6]
    if not gone:
        return ""
    return (f"\n\n[From the run record: this sub-agent was asked to make {', '.join(gone)}, and no call made "
            f"{'them' if len(gone) > 1 else 'it'}.]")


def _leave_out_rejected(obs: dict, bad: list) -> None:
    """Takes out of a sub-agent's report every line and finding that states a figure its own tools never printed.

    Motivation (AUD/USD run, 2026-12-31; owner): a sub-agent wrote regression results no cell had printed. They were marked,
    the lead quoted them all the same, and the run's figure check matched them to unrelated numbers. The report as written is
    kept under ``answer_as_written``."""
    # A finding is a line of the report too, and may state a figure the answer text does not.
    findings = obs.get("findings") if isinstance(obs.get("findings"), list) else []
    for finding in findings:
        bad = bad + [t for t in unverified(str(finding), obs.get("evidence") or [], "") if t not in bad]
    # A figure the lead wrote into the task was not made up by this agent: it stays in the report (and stays marked as
    # unverified, since no tool of this agent printed it). Owner, 2026-12-31.
    task = str(obs.get("task") or "")
    # A bare "3" matches "3 regions": only a figure distinctive enough (a decimal, or three digits or more) is kept that way.
    figures = [str(f) for f in bad if any(c.isdigit() for c in str(f))
               and not (("." in str(f) or sum(c.isdigit() for c in str(f)) >= 3)
                        and grounding.strip_unverified(task, [str(f)])[1])]
    if not figures:
        return
    obs["unverified"] = list(dict.fromkeys((obs.get("unverified") or []) + bad))
    text = str(obs.get("answer") or "")
    evidence = obs.get("evidence") or []
    kept, taken = grounding.strip_unverified(text, figures, by_sentence=True, history=evidence)
    # A finding is prose: a figure that is wrong only for some table row does not remove it.
    printed = grounding.cell_only_figures(text, evidence, figures)
    said = [f for f in findings if not grounding.strip_unverified(str(f), [x for x in figures if x not in printed])[1]]
    if said != findings:
        obs["findings"] = said
    if not taken:
        return
    if all(not line.strip() or line.lstrip().startswith("#") for line in kept.split("\n")):
        kept = "Every line of this report held a figure its tools did not print."
    obs["answer_as_written"] = text
    obs["answer"] = (f"{kept}\n\n[Left out: the sentences and rows stating {', '.join(taken[:12])}. No tool call of this sub-agent "
                     "printed these figures.]" + _printed_instead(evidence, _removed_lines(text, kept)))


def _view(obs: dict) -> dict:
    """What the planner sees of an observation. A sub-agent shows its report, not its own working. A tool's full result
    ("full") is never shown: read_observation pages it and grounding reads it."""
    if obs.get("kind") == "subagent":
        view = {k: obs[k] for k in ("kind", "agent_id", "agent_type", "task", "tools", "status", "answer", "reason",
                                    "limits", "report", "steps", "files", "unverified", "contrary") if k in obs}
        if obs.get("lane") and len(str(view.get("answer", ""))) > LANE_VIEW_CHARS:
            # A fan-out of many lanes would fill the view with reports; the digest carries the findings, and
            # read_observation pages the rest.
            view["answer"] = str(view["answer"])[:LANE_VIEW_CHARS] + "...[read_observation pages the full report]"
        if "answer" in view:
            view["answer"] = _marked(view["answer"], obs.get("unverified"))
        # The forecast itself, as stored: GOLD (2026-12-23) had only the sub-agent's words for it, and they were wrong.
        ran = [d for e in obs.get("evidence") or [] if isinstance(e, dict) and e.get("tool") in contracts.PACK_TOOLS and (d := _delivered(e))]
        return {"_forecast_as_stored": ran[-1], **view} if ran else view
    view = {k: v for k, v in obs.items() if k != "full"} if "full" in obs else obs
    lead = _delivered(obs)
    return {**view, "delivered": lead} if lead else view


DELIVERED_KEYS = {
    "forecast_report": (("window",), ("forecast", "last_observed"), ("forecast", "point"), ("forecast", "q10"),
                        ("forecast", "q90"), ("forecast", "centre", "rule"), ("forecast", "health", "verdict"),
                        ("headline", "verdict")),
    "scenario_forecast": (("end",), ("base_end",), ("weighted_last_shift",), ("base_case_probability",)),
    "simulate_season": (("teams",), ("settings",), ("files",)),
    # Audit of rounds 20261201-100524 and -105237: these results clipped before their verdict in most of their observations,
    # so the reading, the next step and the stored file were never shown to the planner that asked for them.
    "backtest_series": (("best_baseline",), ("wins_out_of",), ("reading",), ("season_used",)),
    "driver_scan": (("use",), ("next",), ("scored",), ("not_scored",)),
    "driver_map": (("advice",), ("minimum",), ("place",)),
    "download_web_data": (("sandbox_file",), ("series_bound",), ("row_count",), ("source",)),
    "download_open_data": (("name",), ("row_count",), ("sandbox_file",)),
    "risk_regime": (("today",),),
}
DELIVERED_CHARS = 1_800   # a digest larger than this is cut item by item, so the clip never reaches the tool's own name

RESEARCH_SOURCES = 10     # sources one research digest lists


def _research_delivered(res: dict) -> dict:
    """What a web research call found, first in its observation: the sources read (id, date, title, site), the pages that
    could not be read, and the counts.

    Motivation vs Logic
    Motivation (audit of rounds 20261201-100524 and -105237): 31 of 67 sub-agents were stopped as stalled after sending the
    same call again. The observation is canonical JSON with sorted keys clipped at OBS_CHARS; a research result opens with
    "events" (dated sentences, often old and off-topic), so the sources, the metrics and even the tool's name were cut off:
    in round -105237 the name was visible in 36 and the sources in 56 of the sub-agents' 134 research observations. The
    planner saw its own arguments followed by old dates, wrote "Starting monetary_policy research" again, and sent the call
    again.
    Logic: copy the sources (without passages or hashes), the failures and the metrics into "delivered", which sorts after
    "args" and survives the clip. Nothing is computed; the full result stays in the ledger and read_observation pages it."""
    out: dict = {}
    sources = [s for s in res.get("sources") or [] if isinstance(s, dict)]
    lines = []
    for s in sources[:RESEARCH_SOURCES]:
        site = re.sub(r"^https?://(?:www\.)?", "", str(s.get("final_url") or s.get("url") or "")).split("/")[0]
        passages = s.get("passages") if isinstance(s.get("passages"), list) else []
        lines.append(" ".join(b for b in (str(s.get("id") or ""), f"({s['date']})" if s.get("date") else "(undated)",
                                          str(s.get("title") or s.get("name") or "")[:90], f"[{site}]",
                                          f"{len(passages)} passages" if passages else "no passage matched") if b))
    out["sources_read"] = lines if lines else "no page was read"
    if len(sources) > RESEARCH_SOURCES:
        out["sources_more"] = len(sources) - RESEARCH_SOURCES
    failed = [f for f in res.get("failed") or [] if isinstance(f, dict)]
    if failed:
        out["not_read"] = [f"{str(f.get('url') or '')[:90]}: {str(f.get('why') or '')[:60]}" for f in failed[:5]]
    for k in ("new_sources", "metrics", "observation_note"):
        if res.get(k) not in (None, "", [], {}):
            out[k] = res[k]
    if res.get("search_diagnostics"):
        out["search_failures"] = len(res["search_diagnostics"]) if isinstance(res["search_diagnostics"], list) else 1
    if (misses := _site_misses(res, sources)):
        out["site_misses"] = misses
    return _fit_digest(out)


def _site_misses(res: dict, sources: list[dict]) -> list[str]:
    """Sites a call asked for with a site: operator that gave none of the sources read.

    Panel round 20261206-194609 (AURATE a4): a lane sent four site:abs.gov.au, site:rba.gov.au and site:aiigroup.com.au queries 16
    times; every call returned unrelated pages (travel blogs, a business registry) and it added each to exclude_urls and asked
    again. The digest listed the sources read, but never that none came from the sites asked for. The note names each site
    with no source and says what works: an address on that site read with web_fetch."""
    hosts = {re.sub(r"^www\.", "", (urlsplit(str(s.get("final_url") or s.get("url") or "")).hostname or "")) for s in sources}
    asked: list[str] = []
    for q in res.get("queries") or []:
        for host in re.findall(r"\bsite:([A-Za-z0-9.-]+)", str(q)):
            host = re.sub(r"^www\.", "", host.lower())
            if host not in asked:
                asked.append(host)
    out = [f"{h}: no source read came from this site; search does not filter by site here, so read one of its pages with "
           "web_fetch (an address from a page you already read) instead of searching again"
           for h in asked if not any(x == h or x.endswith("." + h) for x in hosts)]
    return out[:4]


def _fit_digest(out: dict) -> dict:
    """A digest cut to DELIVERED_CHARS: long lists lose their tail items, long strings their tail, first the largest."""
    while len(canonical(out)) > DELIVERED_CHARS:
        key = max(out, key=lambda k: len(canonical(out[k])))
        v = out[key]
        if isinstance(v, list) and len(v) > 1:
            out[key] = v[:-1]
        elif isinstance(v, str) and len(v) > 120:
            out[key] = v[: max(80, len(v) - 400)] + "..."
        else:
            out[key] = canonical(v)[:200] + "..."
            if len(canonical(out)) > DELIVERED_CHARS:
                out.pop(key)
    return out


def _delivered(obs: dict) -> dict | None:
    """What a forecast or simulation delivered, shown first in the observation.

    Motivation vs Logic
    Motivation (audit of round 20261129-111603): observations are shown as JSON with sorted keys, clipped at OBS_CHARS. A
    forecast_report result is about 11,500 characters and its first key, "combination", holds 4,465 characters of backtest
    detail, so the forecast's window, last observed value, centre and band (from character 4,742) were never shown to the
    planner, the evaluator or the composer. AUUNEMP's answer called a December 2025 news figure (4.1 %) the latest value
    against 4.865 observed; GOLD's answer gave a band edge (4,922) that no tool produced; EPL's evaluator said the
    simulation was not in the evidence, its team table clipped at character 4,260.
    Logic: for these tools, the few fields that state the delivered result are copied to a "delivered" key, which sorts
    just after "args" and survives the clip. Nothing is computed; the full result is still read by the checks."""
    keys = DELIVERED_KEYS.get(str(obs.get("tool") or ""))
    res = obs.get("result")
    if obs.get("tool") in ("web_research", "web_search") and not obs.get("error") and isinstance(res, dict):
        return _research_delivered(res)
    if not keys or obs.get("error") or not isinstance(res, dict):
        return None
    if obs.get("tool") == "simulate_season" and (season := _season_delivered(obs)).get("teams"):
        return season
    out: dict = {}
    for path in keys:
        v: Any = res
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        if v is not None:
            out[".".join(path)] = v
    return _fit_digest(out) if out else None


_SEASON_PROBS = (("title", "title"), ("top_places", "top places"), ("playoff", "play-offs"), ("playoffs", "play-offs"),
                 ("relegation", "relegation"))


def _season_delivered(obs: dict) -> dict:
    """Every team of a season simulation as one line, from the full result, with the settings and the file paths.

    Round 20261129-150148 (EPL): the delivered key copied the summary's team table, which the tool had already cut to one
    row (Brighton) to fit the observation; the composer wrote a table of ten clubs with invented figures (Man City 74.3
    expected points against 63.6 simulated; Arsenal's title chance 24 per cent against 34.3). Twenty lines of about a
    hundred characters fit beside the arguments; file hashes are left out."""
    full = obs.get("full") if isinstance(obs.get("full"), dict) else obs.get("result")
    if not isinstance(full, dict):
        return {}
    rows = [r for r in full.get("teams") or [] if isinstance(r, dict) and r.get("team")]
    rows.sort(key=lambda r: -float(r.get("expected_final") or 0))
    lines = []
    for r in rows:
        fin = r.get("final") if isinstance(r.get("final"), dict) else {}
        bits = [f"now {r.get('current'):g}" if isinstance(r.get("current"), (int, float)) else "",
                f"expected {float(r['expected_final']):.1f}" if isinstance(r.get("expected_final"), (int, float)) else "",
                f"10-90 {fin['p10']:g} to {fin['p90']:g}" if all(isinstance(fin.get(k), (int, float)) for k in ("p10", "p90"))
                else "",
                f"position {float(r['expected_position']):.1f}" if isinstance(r.get("expected_position"), (int, float))
                else ""]
        bits += [f"{label} {100 * float(r[k]):.1f}%" for k, label in _SEASON_PROBS if isinstance(r.get(k), (int, float))]
        lines.append(f"{r['team']}: " + ", ".join(b for b in bits if b))
    out: dict = {}
    if lines:
        out["teams"] = lines
    if isinstance(full.get("settings"), dict):
        out["settings"] = full["settings"]
    files = [f.get("path") for f in full.get("files") or [] if isinstance(f, dict) and f.get("path")]
    if files:
        out["files"] = files
    return out


LANE_VIEW_CHARS = 3_000   # a lane report's answer as the lead's planner sees it
REPORTS_CHARS = 40_000    # the folded sub-agent reports kept in their own words, shared between them
REPORT_MIN_CHARS = 700    # the least one of them gets, however many there are


def _clip(obj: Any, step: int | None = None) -> str:
    s = canonical(obj)
    limit = PAGE_VIEW_CHARS if isinstance(obj, dict) and obj.get("tool") in ("read_observation", "agent_messages") else OBS_CHARS
    if len(s) <= limit:
        return s
    if isinstance(obj, dict) and isinstance(obj.get("error"), str) and obj["error"]:
        # Code review 2026-12-09: sorted keys put a large "args" before "error", so a 1,500-character refusal (with the
        # probabilities that fit) could fall past the clip. The error leads; the rest follows.
        s = f"error: {obj['error']} | " + canonical({k: v for k, v in obj.items() if k != "error"})
    if isinstance(obj, dict) and obj.get("tool"):
        # Sorted keys put "tool" after "result", so a clipped observation lost the name of the call that made it.
        s = f"[{obj['tool']}] " + s
    # Round 3, A5-02: the rest is not lost. The planner is told the step to page it back with read_observation.
    where = f"read_observation with step {step} pages the rest" if step else "clipped"
    return s[:limit] + f"...[clipped; {where}]"


PAGE_CHARS = 9_000        # one read_observation page: a 126-day forecast path took ten steps to read at 3,000
PAGE_VIEW_CHARS = 14_000  # and how much of that step is shown: the page with its framing and escapes, so it is not clipped again
FULL_KEEP_CHARS = 200_000   # a full result longer than this is not kept beside its summary (the ledger still holds it)


def _observation_tool(history: list[dict]) -> Tool:
    """Pages a stored tool result back to the planner (round 3, A5-02). Reads the live history, which a resumed run rebuilds
    from the ledger, so the page is the same text. The result is a ledger entry like any tool call, but it is not charged."""
    def read(args: dict, key: str) -> dict:
        n = args.get("step")
        page = args.get("page", 1) or 1
        if not isinstance(n, int) or not 1 <= n <= len(history) or history[n - 1].get("kind") not in ("tool", "subagent"):
            raise ValueError(f"no observation at step {n}; read a tool result or sub-agent report whose step the evidence shows")
        if not isinstance(page, int):
            raise ValueError("page must be a whole number")
        obs = history[n - 1]
        if obs.get("kind") == "subagent":
            # Mission 17: the view cuts a long lane report and says read_observation pages it, but the pager refused anything
            # that was not a tool result. A sub-agent's report pages here: its answer, structured report and findings, not
            # its working.
            whole = canonical({k: _marked(obs[k], obs.get("unverified")) if k == "answer" else obs[k]
                               for k in ("agent_id", "name", "status", "answer", "report", "findings", "figures",
                                         "limits", "unverified", "files", "contrary") if k in obs})
        else:
            # Round 4 (live panels): the tool's own summary may already have cut the middle (sandbox stdout), so the full
            # result kept beside it is paged when there is one.
            whole = canonical(obs.get("full", obs["result"]) if "result" in obs else {"error": obs.get("error")})
        pages = max(1, -(-len(whole) // PAGE_CHARS))
        page = max(1, min(page, pages))       # past the end is the last page: the reply says how many there are
        out = {"step": n, "page": page, "pages": pages, "text": whole[(page - 1) * PAGE_CHARS:page * PAGE_CHARS]}
        if page < pages:
            out["next"] = page + 1
        return out
    return Tool("read_observation", read, idempotent=True,
                doc="read_observation(step, page): the rest of a tool result the evidence clipped; step is the number the "
                    "clipped line names, page starts at 1 and the result says next when more pages follow")


def _sub_observation_tools(tools: dict[str, Tool], sub_history: list[dict]) -> dict[str, Tool]:
    """A sub-agent's tools with read_observation bound to its own history. Live (round 4 panels): sub-agents inherited the
    lead's pager, so step 5 of a sub-agent paged the lead's step 5."""
    return {**tools, "read_observation": _observation_tool(sub_history)}


def _tool_lines(tools: dict[str, Tool]) -> str:
    if not tools:
        return "- (none)"
    return "\n".join(f"- {name}: {tools[name].doc}" if tools[name].doc else f"- {name}" for name in sorted(tools))


# Tools whose later successful call replaces an earlier one with the same key (the tool, the horizon, and for
# forecast_report its centre).
# Audit of round 20261128-173823: the finish evaluator judged AUUNEMP five times on a 24-step forecast_report the lead had
# already re-run at 25 steps (eval:d0:22-26), AURATE on a superseded scenario run, and SPX read one run's figures as
# another's. Each older result now says which step replaced it, and only its head is shown.
SUPERSEDED_TOOLS = ("forecast_report", "scenario_forecast", "simulate_season", "forecast", "season_backtest")
SUPERSEDED_CHARS = 400


def _supersede_key(obs: dict) -> tuple | None:
    if obs.get("kind") != "tool" or obs.get("tool") not in SUPERSEDED_TOOLS or "error" in obs or "result" not in obs:
        return None
    args = obs.get("args") if isinstance(obs.get("args"), dict) else {}
    # The horizon is part of the key: round 20261128-201606 (AUUNEMP) re-ran a 24-step combination after the 25-step one
    # the answer quoted, and hiding the 25-step run left its figures unverified. A re-run on the same horizon (a longer
    # series, new settings) replaces the earlier one.
    return (obs["tool"], str(args.get("centre") or "") if obs["tool"] == "forecast_report" else "", str(args.get("horizon")))


def superseded_by(history: list[dict], start: int = 1) -> dict[int, int]:
    """{position: position of the later call that replaced it}, positions numbered from ``start`` as in the evidence."""
    latest: dict[tuple, int] = {}
    out: dict[int, int] = {}
    for n in range(len(history) - 1, -1, -1):
        key = _supersede_key(history[n])
        if key is None:
            continue
        if key in latest:
            out[n + start] = latest[key]
        else:
            latest[key] = n + start
    return out


def _evidence_lines(history: list[dict], start: int = 1) -> str:
    # Each observation is clipped on its own, so the goal and the tool list are never cut off by a long result.
    if not history:
        return "(none yet)"
    replaced = superseded_by(history, start)
    lines = []
    for n, obs in enumerate(history, start=start):
        if n in replaced:
            head = canonical(_view(obs))[:SUPERSEDED_CHARS]
            lines.append(f"{n}. [SUPERSEDED by step {replaced[n]}: a later {obs.get('tool')} call replaced this result; "
                         f"judge and quote step {replaced[n]}, not this one] {head}...")
        else:
            lines.append(f"{n}. {_clip(_view(obs), obs.get('step'))}")
    return "\n".join(lines)


def _question_texts(questions: Any) -> list[tuple[str, str]]:
    """(header, question) pairs from a stored question set. Old ledger entries may lack the questions; they give none."""
    out = []
    for q in questions if isinstance(questions, list) else []:
        if isinstance(q, dict) and isinstance(q.get("question"), str):
            out.append((str(q.get("header", "")).strip().lower(), " ".join(q["question"].split()).lower()))
    return out


def _decisions(history: list[dict]) -> list[str]:
    """Every answer the person has given in this mission, verbatim and in order. Kept out of the folded memory on purpose:
    a decision that compaction drops would be asked again, which is the defect this guards against."""
    lines = []
    for h in history:
        if h.get("kind") not in ("ask_user", "evaluator_question") or not h.get("answers"):
            continue
        asked = [q for q in (h.get("questions") or []) if isinstance(q, dict) and q.get("question")]
        answers = canonical(h["answers"])
        if len(answers) > 300:
            answers = answers[:300] + "...[clipped]"
        topic = " / ".join(" ".join(q["question"].split())[:160] for q in asked) or "(question not stored)"
        lines.append(f"- {topic} -> {answers}")
    return lines


def _folded_reports(history: list[dict], covered: int) -> str:
    """What the sub-agents reported, in their own words, once their steps are folded into the memory.

    Motivation vs Logic
    Motivation: a folded report became one memory line of 240 characters. The lead, the judge and the writer all read the same
    memory, so by the time an answer was written the research it had commissioned was gone from sight (comparison run HOUSING,
    2026-12-22: eleven researchers, and an answer that called itself "purely extrapolative"; reports ran to 2,200 characters at
    the median). Logic: every folded report that was not replaced by a later one is kept from its start, the space shared
    between them, with the step that pages the rest."""
    kept = [(n, h) for n, h in enumerate(history[:covered], start=1)
            if h.get("kind") == "subagent" and not h.get("superseded_by") and str(h.get("answer") or "").strip()]
    if not kept:
        return ""
    room, blocks = REPORTS_CHARS, []
    for left, (n, h) in zip(range(len(kept), 0, -1), sorted(kept, key=lambda k: len(str(k[1]["answer"])))):
        text = str(h["answer"]).strip()
        share = max(REPORT_MIN_CHARS, room // left)          # shortest first, so what a short report leaves goes to the longer ones
        if len(text) > share:
            text = text[:share] + f"...[read_observation with step {h.get('step') or n} pages the rest]"
        room -= min(len(text), share)
        blocks.append((n, f"[{h.get('agent_id')}, {h.get('status')}] {' '.join(str(h.get('task') or '').split())[:160]}\n{text}"))
    return "\n\n".join(b for _, b in sorted(blocks))


def _evidence_block(history: list[dict], memo: Memo) -> str:
    parts = []
    decided = _decisions(history)
    if decided:
        parts.append("Decisions the person has already made (verbatim; act on them, and do not ask about these again):\n"
                     + "\n".join(decided))
    if memo.text:
        parts.append("Memory of earlier steps (compacted; every figure is as a tool printed it):\n" + memo.text)
    if reports := _folded_reports(history, memo.covered):
        parts.append("What your sub-agents reported earlier, in their words (a report marked partial or not_met still established "
                     "what it states). You hold them all here, so nobody needs to fetch them for you; agent_messages action=report "
                     "gives one in full:\n" + reports)
    parts.append("Evidence so far (oldest first):\n" + _evidence_lines(history[memo.covered:], start=memo.covered + 1))
    return "\n\n".join(parts)


def _without_own_words(history: list[dict]) -> list[dict]:
    """The history without what the lead wrote as an answer and what was said of it: an answer is not evidence for itself.

    Sydney rents (2026-12-23): "vacancy 6.8%" stood in no result, only in the lead's own finish, and the claim check, given that
    finish among its passages, called the figure supported. Places are kept, because the memory counts entries."""
    return [{"kind": h.get("kind"), "note": "the lead's own draft or a verdict on it: left out, it is not evidence"}
            if h.get("kind") in ("finish", "evaluation", "blocked", "pivot") else h for h in history]


_VERDICT_STUBS = re.compile(r"^\d+\. (?:evaluation|finish|blocked|pivot): .*(?:\n|$)", re.M)


def _memo_without_verdicts(memo: Memo) -> Memo:
    """A copy of the memory without the one-line stubs of drafts and verdicts. A memory the model wrote itself at a part
    boundary is prose and is left as it is."""
    return Memo(_VERDICT_STUBS.sub("", memo.text), memo.covered)


# A new question is the same question as an earlier one when its header matches or its wording is nearly identical. Two
# questions about one decision are one decision: the second is dropped and the earlier answer stands.
SAME_QUESTION_RATIO = 0.75


# Values a question is about: dates, and numbers of three or more digits. Two questions that name the same dates and
# figures are about the same decision even when the wording differs (a re-phrased promo-window question is one decision).
_ANCHOR = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}|\d{3,}(?:[.,]\d+)?")
ANCHOR_SHARE = 0.5


def _same_anchors(a: str, b: str) -> bool:
    """True when two questions name at least two of the same values and most of the values either one names."""
    xa, xb = set(_ANCHOR.findall(a)), set(_ANCHOR.findall(b))
    shared = xa & xb
    return len(shared) >= 2 and len(shared) / len(xa | xb) >= ANCHOR_SHARE


# Percentages (interval levels and bounds) and time units (horizons, periods) set what a question asks. Dates and plain figures are
# not included: live run 04 (test_goal_decisions) re-worded a promo question whose end date moved by one day and was the same decision.
_QUALIFIER = re.compile(r"\d+(?:[.,]\d+)*\s?%|\b(?:day|week|month|quarter|year|hour|minute)s?\b", re.I)


def _qualifiers(text: str) -> list[str]:
    """The percentages and time units a question names, in order-free form.

    Audit round 6m, item 2: "the 80% interval?" and "the 90% interval?" are alike in wording, so the stored answer to the first
    was replayed for the second ("not asked again"), and "horizon in weeks?" was replayed for "horizon in days?". A question that
    names other levels or units is a different question, whatever its wording or header."""
    return sorted(re.sub(r"\s", "", m.group()).lower() for m in _QUALIFIER.finditer(text))


def _already_asked(questions: list[dict], history: list[dict]) -> tuple[list[dict], list[str]]:
    """Split a new question set into the questions still open and the ones already asked and answered before."""
    earlier = [pair for h in history if h.get("kind") in ("ask_user", "evaluator_question") and h.get("answers")
               for pair in _question_texts(h.get("questions"))]
    if not earlier:
        return questions, []
    import difflib
    open_qs, repeated = [], []
    for q in questions:
        head = str(q.get("header", "")).strip().lower()
        text = " ".join(str(q.get("question", "")).split()).lower()
        qual = _qualifiers(text)
        same = any(_qualifiers(et) == qual
                   and ((head and head == eh) or difflib.SequenceMatcher(None, text, et).ratio() >= SAME_QUESTION_RATIO
                        or _same_anchors(text, et))
                   for eh, et in earlier)
        (repeated if same else open_qs).append(q)
    return open_qs, [str(q.get("question", ""))[:160] for q in repeated]


# Round 3 (A5-09, A3-10): live electricity mission, 2026-11-22, identical (tool, arguments) calls recurred 21 times (panel_backtest
# 6, sandbox_python 9). Web calls are re-run because the web changes; notes and the read-only tools change with the ledger.
# VN Unemployment (2026-11-27): the same web_search ran twice in a row, twice, and the stall rule stopped the mission. The web
# does not change within one mission, so an identical web call is answered with the earlier result like any other call.
REPEAT_EXEMPT = frozenset(READ_ONLY)
# A call whose result depends only on its arguments, so an identical call after an unrelated cell is still the same result.
PURE_TOOLS = frozenset({"sandbox_python"})
WEB_TOOLS = frozenset({"web_research", "web_search", "web_fetch", "search_open_data"})


# Round 6m, goal audit item 1. A sandbox cell is the same call when its code, read as Python (comments and layout dropped), is the
# same and each carried file the code can read holds the same bytes. Live stored missions (data/prophet.sqlite, 2026-11-23): 553 of
# 4,917 sandbox cells had the code of an earlier cell. Auto-carry mounts every newest data file of the mission, so a cell that reads
# one file gained a carry entry each time another output appeared, and a re-run of an upstream cell wrote a new run folder with the
# same bytes. A comment that named the run changed the code text. None of these can change what the cell prints or writes.
_LAYOUT = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER})
# Code that reads the carried folder as a whole (a listing, a glob, a walk) depends on every carried file, not on the names it spells.
CARRY_LISTING = re.compile(r"carried|listdir|glob|scandir|walk|iterdir")
RUN_FOLDER = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?=/)")    # a run folder in a path: data/sandbox/<run id>/program.py


@functools.lru_cache(maxsize=512)
def _code_form(code: str) -> str:
    """The code as Python reads it: its tokens, with comments and layout dropped. Text that does not tokenise is kept as it is."""
    try:
        return " ".join(t.string for t in tokenize.generate_tokens(io.StringIO(code).readline) if t.type not in _LAYOUT)
    except (tokenize.TokenError, SyntaxError):
        return code


def _output_digests(history: list[dict]) -> dict[tuple[str, str], str]:
    """The sha256 of each file a sandbox run wrote, by (run id, path), from the stored results. Read from the history only, so a
    resumed run makes the same decision whatever is still on disk. A result too large to keep has no digest here."""
    digests: dict[tuple[str, str], str] = {}
    for h in history:
        if not isinstance(h, dict) or h.get("kind") != "tool" or h.get("tool") != "sandbox_python":
            continue
        res = h.get("full", h.get("result"))
        if not isinstance(res, dict) or not isinstance(res.get("run_id"), str):
            continue
        for o in res.get("outputs") or []:
            if isinstance(o, dict) and isinstance(o.get("path"), str) and isinstance(o.get("sha256"), str):
                digests[(res["run_id"], o["path"])] = o["sha256"]
    return digests


def _cell_key(args: Any, digests: dict[tuple[str, str], str]) -> str:
    """What a sandbox cell computes from: its code, and each carried file the code can read, by its bytes where they are known and by
    its run where they are not. A carried file the code cannot read is left out, so mounting it again changes nothing."""
    if not isinstance(args, dict) or not isinstance(args.get("code"), str):
        return canonical(args)
    code = args["code"]
    listing = bool(CARRY_LISTING.search(code))
    carried = []
    for c in args.get("carry") or []:
        if not isinstance(c, dict):
            continue
        run, rel = str(c.get("run_id", "")), str(c.get("file", ""))
        name = rel.rsplit("/", 1)[-1]
        if not listing and name.rsplit(".", 1)[0] not in code:
            continue          # the name (or its stem, which the name contains) is not in the code: the cell cannot read this file
        carried.append([name, digests.get((run, rel)) or [run, rel]])
    return canonical({"code": _code_form(code), "carried": carried})


def _refused_unchanged(name: str, args: Any, history: list[dict]) -> bool:
    """True when the newest entry of the history is a refusal of this same call: the lead sent it again with nothing run since.
    Read from the stored history, so a resumed run decides the same way."""
    if not history:
        return False
    last = history[-1]
    return bool(last.get("kind") == "tool" and last.get("rejected") and last.get("tool") == name
                and canonical(last.get("args")) == canonical(args))


def _repeat_of(name: str, args: Any, history: list[dict]) -> int | None:
    """The 1-based position of the earlier identical call, or None. Read from the stored history, so a resumed run makes the
    same decision and sends nothing to the tool."""
    if name in REPEAT_EXEMPT:
        return None
    pure = name in PURE_TOOLS
    digests = _output_digests(history) if pure else {}
    want = _cell_key(args, digests) if pure else canonical(args)
    for pos in range(len(history), 0, -1):          # the most recent identical call
        h = history[pos - 1]
        if h.get("kind") != "tool" or h.get("tool") != name or h.get("repeat_of"):
            continue
        same = _cell_key(h.get("args"), digests) == want if pure else canonical(h.get("args")) == want
        if same:
            # A cell may have written the files the tool reads: live, a forecast was blocked until it ran again after the
            # inspection. So a call made after any sandbox cell is run again, not answered with a pointer.
            # sandbox_python is not one of them: its result depends only on its code and on the carried bytes it reads, so an
            # identical cell is answered with a pointer. Live Beijing e14af4bd (2026-11-23): 12 sandbox cells in a row re-ran the
            # same code after another cell had run, and the stall rule stopped the mission at 56 calls.
            if (not pure and name not in WEB_TOOLS
                    and any(x.get("kind") == "tool" and x.get("tool") == "sandbox_python" for x in history[pos:])):
                return None
            return pos
    return None


_DEAD_PAGE = re.compile(r"already answered HTTP (?:404|410)|HTTP (?:404|410)\b|not found", re.I)
# Panel round 20261206-194609: five of the eleven repeat-stopped lanes re-sent an address that had answered HTTP 403 (a bot
# wall) or 404, the last three of them again with render set, and the note named no other page. A refusal on a 403 or on a
# bot check gets the same list, and says that render does not change the address.
_BLOCKED_PAGE = re.compile(r"already answered HTTP (?:401|403|429|451)|HTTP (?:401|403|429|451)\b|bot check|CAPTCHA", re.I)
_URL = re.compile(r"https?://[^\s\"'<>\\)\]]+")
KNOWN_PAGES = 6


def _known_pages(args: Any, history: list[dict]) -> list[str]:
    """Addresses on the same site as a dead page that this agent's earlier results returned (search hits, links, fetched pages),
    newest first, without the dead one and without any address that itself failed.

    Panel round 20261206-180816: 10 lanes ended partial on repeats. The commonest was a lane guessing RBA addresses that
    answered 404 and re-sending them with other queries; the refusal said "choose another page" and named none, while its own
    web_research results already held working rba.gov.au pages. Claude Code and Codex leave this to the model; here the
    candidates come from the stored results, so a replay names the same ones."""
    from urllib.parse import urlsplit
    url = str((args or {}).get("url") or "") if isinstance(args, dict) else ""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    if not host:
        return []
    dead = {url.rstrip("/")}
    for h in history:
        if h.get("kind") == "tool" and h.get("error") and isinstance(h.get("args"), dict) and h["args"].get("url"):
            dead.add(str(h["args"]["url"]).rstrip("/"))
    seen: list[str] = []
    for h in reversed(history):
        if h.get("kind") != "tool" or "result" not in h or h.get("repeat_of"):
            continue
        for u in _URL.findall(canonical(h.get("result"))):
            u = u.rstrip(".,;")
            if (urlsplit(u).hostname or "").removeprefix("www.") != host or u.rstrip("/") in dead or u in seen:
                continue
            seen.append(u)
            if len(seen) >= KNOWN_PAGES:
                return seen
    return seen


def _dead_page_help(obs: dict, history: list[dict]) -> None:
    """Adds to a refused or dead page's error what the agent can do instead: the same-site pages its own results returned, or
    that the site refuses automated reads, and that render does not change a refused address."""
    err = str(obs.get("error") or "")
    dead, blocked = bool(_DEAD_PAGE.search(err)), bool(_BLOCKED_PAGE.search(err))
    if not (dead or blocked):
        return
    alts = _known_pages(obs.get("args"), history)
    if alts:
        err += " Pages on the same site your earlier results returned: " + "; ".join(alts)
    elif blocked:
        err += (" This site refuses automated reads and none of its other pages came up in your results. Another site, "
                "other wording, or a finish that names what the site would have supplied, remain available")
    if "already answered" in err and isinstance(obs.get("args"), dict) and obs["args"].get("render"):
        err += ". Setting render does not change the address, so it is refused too"
    obs["error"] = err


RUN_HELP_RUNS = 4        # runs named in a refused source's help, newest first
RUN_HELP_FILES = 6


def _run_id_help(obs: dict, history: list[dict]) -> None:
    """Adds to a "source needs run_id" refusal the runs of this mission and the files each wrote, so the call can copy a real id.

    Round 20261207-100906 (EPL, mission c598d2d2): simulate_season was refused five times because source named run_id "2" or
    none. The lead had five runs' ids in its own results but the refusal said only that an id is 32 characters; the mission
    ended partial on the repeat. Derived from the stored history, so a replay writes the same text."""
    err = str(obs.get("error") or "")
    if "source needs run_id" not in err or "Runs of this mission" in err:
        return
    runs = [(rid, sorted(paths)) for rid, paths in _runs_with_outputs(history) if any(p.startswith("out/") for p in paths)]
    if not runs:
        return
    rows = [f"{rid}: " + ", ".join(p for p in paths if p.startswith("out/"))[:240] for rid, paths in runs[-RUN_HELP_RUNS:][::-1]]
    obs["error"] = (err + ". Runs of this mission and the out/ files each wrote (newest first; copy the run_id of the run that "
                    "wrote the file you mean): " + "; ".join(rows))


REPEAT_EXCERPT = 6000   # characters of an earlier result a repeated call is answered with. Mission 18: Claude Code and Codex keep
                        # a tool result verbatim in the child's context (research_notes/Agent loop durability); a lane that
                        # re-sent a call here saw 1,500 characters of it and asked again (panel round 20261206-160415).


# Python's own wording only: "3 missing files were skipped" in a cell's printed text is not a file that was not there.
_MISSING_FILE = re.compile(r"FileNotFoundError|\[Errno 2\] No such file or directory")


def _missing_file_line(obs: dict) -> str:
    """The line in which a code cell said a file is not there; "" when none did."""
    res = obs.get("full") if isinstance(obs.get("full"), dict) else obs.get("result")
    if obs.get("tool") != "sandbox_python" or not isinstance(res, dict):
        return ""
    lines = "\n".join(str(res.get(k) or "") for k in ("stdout", "stderr", "stderr_tail")).splitlines()
    return next((ln.strip()[:200] for ln in reversed(lines) if _MISSING_FILE.search(ln)), "")


def _repeat_obs(name: str, args: Any, history: list[dict], pos: int) -> dict:
    earlier = history[pos - 1]
    obs = {"kind": "tool", "tool": name, "args": args, "repeat_of": pos, "sig": _signature(earlier),
           "outcome": _progress_key(earlier),      # the stall key of the call it points to (round 7)
           # Round 20261204-215931: seven lanes re-sent a call they had made, four or five times each, because "read that
           # result there" named no tool. The note names the one that reads it.
           "note": (f"this call was already made at step {pos}; it gave the same result and was not run again. Its result is "
                    f"step {pos}. read_observation can read that step again. Other arguments, another tool, and finish stay available.")}
    if "error" in earlier:
        obs["error"] = earlier["error"]
        obs["note"] = obs["note"].replace("gave the same result", "gave the same error")
    elif "result" in earlier:
        # Mission 16 (lane survey of 69 sub-agents): 40 ended on repeat stops after a median of 10 successful calls and no
        # recorded finding; they re-sent a call because its result had left their view. The start of that result now comes
        # back with the pointer, so the answer to the repeat is the content, not only a step number. Stored with the
        # observation, so a replay shows the same text.
        whole = canonical(earlier.get("full", earlier["result"]))
        obs["earlier_result"] = whole[:REPEAT_EXCERPT] + ("...[read_observation pages the rest]" if len(whole) > REPEAT_EXCERPT
                                                         else "")
    if missing := _missing_file_line(earlier):
        # Panel rounds to 2026-12-31: a cell that had printed a missing file was sent again unchanged.
        obs["note"] += (f" That run reported: \u00ab{missing}\u00bb. A run starts in an empty folder: a file from an earlier "
                        "run is there only when 'carry' names that run and the file.")
    if earlier.get("rejected"):
        obs["rejected"] = True     # an identical refused call is refused again, and is not charged
    if earlier.get("coverage_note"):
        # Live Beijing rep4: after the finish was refused for 3 of 12 stations, the same backtest was sent three more times.
        # The repeat says what the call is short of, not only that it was made.
        obs["coverage_note"] = earlier["coverage_note"]
        obs["note"] += " It is short of entities: " + earlier["coverage_note"]
    return obs


def _calls_used(history: list[dict]) -> int:
    """The lead agent's tool calls so far: the count the planner's allowance is held to. A delegated sub-agent's calls are
    not in it; they have their own grant (see ``_delegated_calls``). Round 3, A5-01: before, they were, so a lead that
    delegated four analysts was forced to finish with its own allowance unused. Reads of playbooks, notes and stored
    observations are not work, and an unknown-tool slip never reached the runtime."""
    return sum(1 for h in history if h.get("kind") == "tool" and h.get("tool") not in UNCHARGED
               and not str(h.get("error", "")).startswith("unknown tool")
               and "repeat_of" not in h and not h.get("rejected"))


def _delegated_calls(history: list[dict]) -> int:
    """Tool calls the lead's sub-agents made, counted against their own grant (round 3, A5-01)."""
    total = 0
    for h in history:
        if h.get("kind") == "subagent":
            total += _calls_used(h.get("evidence") or []) + _delegated_calls(h.get("evidence") or [])
    return total


def _error_signature(h: dict) -> str | None:
    """The last line of a failed tool call's error, with numbers and run ids removed, or None when the call did not fail."""
    if h.get("kind") != "tool":
        return None
    res = h.get("result")
    text = h.get("error") or (res.get("stderr_tail") if isinstance(res, dict) and res.get("ok") is False else None)
    if not text:
        return None
    lines = [ln for ln in str(text).strip().splitlines() if ln.strip()]
    # A whitespace-only error still failed: it gets one fixed signature, so repeats of it still count as one failure (round 6n).
    last = lines[-1] if lines else "the tool failed without a message"
    return re.sub(r"[0-9a-f]{32}|\d+", "#", last)[:160]


def _failing_line(h: dict) -> str:
    """The program line that raised, read from the traceback's last program.py frame ('' when it is not there)."""
    res = h.get("result")
    text = str(h.get("error") or (res.get("stderr_tail") if isinstance(res, dict) else "") or "")
    lines = text.splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if "program.py" in lines[i] and i + 1 < len(lines):
            return lines[i + 1].strip()[:200]
    return ""


def _repeat_error_note(history: list[dict]) -> str:
    """When the newest tool calls failed the same way three times running, say so, quote the failing line and say what to do. One
    live mission rewrote its whole pipeline 28 times to meet the same wrong file path, another read a flags array as a dict 30 times.
    After five identical failures the advice is a fresh context: a delegated analyst starts without the failed attempts. The note
    changes the planner's approach; it blocks nothing."""
    run = []
    for h in reversed(history):
        if h.get("kind") != "tool":
            continue
        sig = _error_signature(h)
        if not sig or (run and sig != run[0][0]):
            break
        run.append((sig, h))
        if len(run) == 8:
            break
    if len(run) < 3:
        return ""
    line = _failing_line(run[0][1])
    text = ("The last " + str(len(run)) + " tool calls failed with the same error: " + run[0][0]
            + (f" at the line `{line}`" if line else "") + ". The whole program was rewritten and the error stayed. "
            "Files under in/ and in/carried, and what the function returns, are still the facts. A change limited to the "
            "failing line, or the same step in plain pandas, is one route.")
    if len(run) >= 5:
        text += (" This is not converging. An analyst sub-agent with a fresh context is available, with the goal, the file "
                 "and run id it needs, and this error.")
    return text


AUTO_REPEAT = 5          # identical failures in a row after which the harness hands the step to a fresh analyst


def _panel_hint(history: list[dict], full: Callable[[str], list] | None = None) -> dict | None:
    """The grouping column of a long panel (several entities sharing dates), read from inspect_data's full profile, or None.
    The loop's history holds the planner's compact view of a result, so the full one is read from the ledger when given."""
    results = list(full("inspect_data")) if full is not None else []
    results += [h.get("result") for h in history if h.get("kind") == "tool" and h.get("tool") == "inspect_data"]
    for res in results:
        prof = res.get("profile") if isinstance(res, dict) else None
        if not isinstance(prof, dict):
            continue
        cols = prof.get("columns") or []
        time_col = next((c for c in cols if c.get("kind") == "time" and (c.get("duplicate_timestamps") or 0) > 0), None)
        groups = [c for c in cols if c.get("kind") == "text" and 2 <= (c.get("unique") or 0) <= 200]
        nums = [c["name"] for c in cols if c.get("kind") == "number"]
        if time_col and groups and nums:
            return {"file": res.get("file"), "time": time_col["name"], "entity": groups[0]["name"],
                    "entities": groups[0]["unique"], "values": nums[:6]}
    return None


LAST_DATE = re.compile(r"\blast=(\d{4}-\d{2}-\d{2})")


def _data_facts(history: list[dict], full: Callable[[str], list] | None = None) -> dict:
    """The inspected file names and the last date in their time columns, for a researcher's brief (round 3, A4-08 and
    A3-08: web_research scopes a regional family by region and places dated events against data_end). Reads the full
    inspect_data profile when the ledger is given, else the planner's compact column lines."""
    files, ends = [], []
    results = list(full("inspect_data")) if full is not None else []
    results += [h.get("result") for h in history if h.get("kind") == "tool" and h.get("tool") == "inspect_data"]
    for res in results:
        if not isinstance(res, dict):
            continue
        if res.get("file") and res["file"] not in files:
            files.append(str(res["file"]))
        prof = res.get("profile")
        cols = prof.get("columns") if isinstance(prof, dict) else res.get("columns")
        for c in cols or []:
            if isinstance(c, dict) and c.get("kind") == "time" and c.get("last"):
                ends.append(str(c["last"])[:10])
            elif isinstance(c, str) and ": time" in c and (m := LAST_DATE.search(c)):
                ends.append(m.group(1))
    valid = [e for e in ends if re.fullmatch(r"\d{4}-\d{2}-\d{2}", e)]
    return {"files": files[:4], "data_end": max(valid) if valid else None}


def _last_failure(history: list[dict]) -> tuple[str, str]:
    """(code of the newest failed sandbox cell, its last error line), for a hand-over brief."""
    for h in reversed(history):
        if h.get("kind") == "tool" and _error_signature(h):
            code = str((h.get("args") or {}).get("code", ""))[:2500]
            return code, _error_signature(h) or ""
    return "", ""


OPTION_FIGURE = re.compile(r"[-+]?\d[\d,]*\.\d+|[-+]?\d[\d,]*\s*(?:%|percent|pts?\b|points?\b|wins?\b|losses\b|"
                           r"goals?\b|games?\b)", re.IGNORECASE)


# 2026-12-23: a bare "leader" (an option "Acme Corp (market leader)") is not a league position. The claim needs an ordinal, or the
# words that name a standing: "current leader", "league leader", "current standing".
RANK_CLAIM = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)\s+(?:place|after|in the (?:table|league|standings)|position)\b"
                        r"|\b(?:current|league) leaders?\b|\bcurrent(?:ly)? (?:standing|position)s?\b|\bby current standing\b",
                        re.I)
STANDINGS_EVIDENCE = re.compile(r"\bstandings?\b|\bleague table\b|\bposition\b|\bpts\b", re.I)


def _option_figure_problems(questions: list, history: list[dict], goal: str) -> list[str]:
    """A figure in a question option must come from the evidence. Round 20 (EPL, 2026-11-27): the options named
    "Liverpool (28 points)" while the downloaded table said 21, the person chose on that figure, and the run ended partial."""
    problems = []
    for i, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        for j, o in enumerate(q.get("options") or []):
            if not isinstance(o, dict):
                continue
            text = f"{o.get('label') or ''} {o.get('description') or ''}"
            stated = [m.group(0) for m in OPTION_FIGURE.finditer(text)]
            if not stated:
                continue
            bad = unverified(" ".join(stated), history, goal)
            if bad:
                problems.append(f"questions[{i}].options[{j}] states {', '.join(bad[:3])}, which no tool printed: take "
                                "the figure from the fetched data or leave it out of the option")
    # Round 21 (EPL, 2026-11-27): the options said "Current leader", "2nd after 12 rounds", "4th after 12 rounds" before any
    # table was computed; the fetched results had Brighton 2nd and Chelsea 8th, and 110 matches were 11 rounds.
    ranked = [f"questions[{i}].options[{j}]" for i, q in enumerate(questions) if isinstance(q, dict)
              for j, o in enumerate(q.get("options") or []) if isinstance(o, dict)
              and RANK_CLAIM.search(f"{o.get('label') or ''} {o.get('description') or ''}")]
    if ranked and not any(STANDINGS_EVIDENCE.search(str(h.get("result"))) for h in history
                          if h.get("kind") == "tool" and "error" not in h):
        problems.append(f"{', '.join(ranked[:3])} name a league position, but no tool has computed the standings yet: compute "
                        "the table from the fetched results first (points, played, position), then build the options from it")
    return problems


def _last_failed_tool(history: list[dict]) -> str | None:
    """The tool of the newest failed call, or None."""
    for h in reversed(history):
        if h.get("kind") == "tool" and _error_signature(h):
            return h.get("tool")
    return None


def _stored_step_name(ctx: Ctx) -> str | None:
    """The name of the step the ledger already holds at the next position, or None on a fresh run."""
    store, mid = getattr(ctx, "store", None), getattr(ctx, "mission_id", None)
    if store is None or mid is None:
        return None
    rec = store.step_record(mid, ctx.step_idx + 1)
    return rec["name"] if rec is not None and rec.get("status") == "done" else None


def _ledger_skipped_act(ctx: Ctx, act_name: str) -> bool:
    """True when the ledger already holds a different step where this act step would go: the stored run did not call the
    tool at this point. Live GOLD a00e870d (2026-11-28): "replay diverged at step 18: the ledger has 'plan:d0:9', the program
    asked for 'act:d0:8'" after the tool set grew between parts."""
    stored = _stored_step_name(ctx)
    return stored is not None and stored != act_name


def _stuck_agent(stuck: tuple | None) -> str:
    """The sub-agent type for a stuck checklist item: the type its own record names (contracts.progress sets one per step), or
    a researcher when it names none. Decided by the record, not by the wording of the step.

    Motivation (live electricity rep5, 2026-11-22): "compare with the simple baselines (backtest_series)" matched a word and went
    to an analyst, whose tools have no backtest. The step now carries its own type, so a word cannot send it elsewhere."""
    named = stuck[3] if stuck and len(stuck) > 3 else None
    return named if named in agents.TYPES else "researcher"


def _harness_plan(goal: str, history: list[dict], tools: dict[str, Tool],
                  full: Callable[[str], list] | None = None, stuck: tuple | None = None, forecast: bool = True) -> dict | None:
    """Repairs the harness starts itself. It starts no research and no forecast preparation: which series to assemble, which
    drivers to scan, and whether to fan a panel out, is the model's decision (architecture section 13, 2026-12-22). Two
    situations are delegated:
    1. a failed or HTML download whose page is already stored: the table is claimed and extracted;
    2. the same sandbox failure five times in a row: a fresh-context analyst gets the failing cell and the error.
    A repeated call is not handed to a fresh analyst: the planner is told the result already exists and chooses the next
    step. ``stuck`` is kept for callers and ignored here. ``forecast`` is kept for callers; research tools stay on offer
    either way.
    Each fires at most once per mission (or once per failure signature or item), and the decision is stored as a step."""
    auto = [h for h in history if h.get("kind") == "subagent" and h.get("auto")]
    kinds = {h.get("auto") for h in auto}
    if "table-claim" not in kinds and "extract_page_tables" in tools and contracts.html_download_urls(history):
        urls = contracts.extract_target_urls(history)
        claimed = any(h.get("kind") == "tool" and h.get("tool") == "state_table_claim" and not h.get("error") for h in history)
        if urls and not claimed:
            named = ", ".join(urls)
            return {"action": "delegate", "auto": "table-claim", "agent_type": "principal_analyst",
                    "rationale": "a download returned a page that web_fetch already stored; the series stays unbound until that page is read",
                    "task": "A file download returned an HTML page while working on this goal: " + goal
                            + "\nThe page is already stored at: " + named
                            + ". extract_page_tables can list the tables on a stored page. "
                            "A different series stored under the requested name would not be the downloaded page.",
                    "deliverable": "The claim and each candidate dataset id. Say when the series is still unbound.",
                    "constraints": "The stored pages are the source. Binding and forecasting stay with the lead."}
    if max(_error_run(history), _error_recurrence(history)) >= AUTO_REPEAT:
        code, err = _last_failure(history)
        key = "repeat:" + err
        # VN Unemployment (2026-11-27): repeated HTTP 404s from downloads were handed to an analyst, who has no download
        # tools and could only retype numbers. A failing download is the planner's to reroute (the refusal names the next
        # call); only a failing analysis cell goes to a fresh analyst.
        if key not in kinds and "sandbox_python" in tools and _last_failed_tool(history) == "sandbox_python":
            return {"action": "delegate", "auto": key, "agent_type": "analyst",
                    "rationale": "the same step failed five times in a row; a fresh context gets it working",
                    "task": "A lead agent working on this goal could not get one analysis step to run: " + goal + "\n\nIts last "
                            "attempt failed with: " + err + "\n\nThe cell was:\n```python\n" + code + "\n```\nGetting this step to work usually means "
                            "reading the error, checking what the inputs and helpers really are (print df.columns, df.dtypes, the "
                            "helper's return value), changing what is wrong, and using plain pandas where a helper is unclear. Save "
                            "what the step was meant to produce under out/.",
                    "deliverable": "The run id and the files the working cell wrote, what each holds, the key figures it "
                                   "printed, and one sentence on what was wrong before.",
                    "constraints": "Do not forecast. Keep printed output short. Do not rewrite unrelated analysis."}
    if "table-claim" not in kinds and "state_table_claim" in tools:
        download_failed = any(h.get("kind") == "tool" and h.get("tool") == "download_web_data" and h.get("error") for h in history)
        claimed = any(h.get("kind") == "tool" and h.get("tool") == "state_table_claim" and not h.get("error") for h in history)
        if download_failed and not claimed:
            failed_urls = [str((h.get("args") or {}).get("url") or "") for h in history
                           if h.get("kind") == "tool" and h.get("tool") == "download_web_data" and h.get("error")]
            named = ", ".join(u for u in failed_urls if u) or "the failed address"
            return {"action": "delegate", "auto": "table-claim", "agent_type": "principal_analyst",
                    "rationale": "a file download failed; the series name stays unbound until a claim is checked",
                    "task": "A file download failed while working on this goal: " + goal
                            + "\nThe failed address is " + named
                            + ". The series name stays unbound until a claim is checked. "
                            "extract_page_tables can list tables on a stored page. "
                            "A different series stored under the requested name would not be the downloaded series. "
                            "An address that no page listed is not a source.",
                    "deliverable": "The claim, each signal, and any candidate dataset id. Say when the series is still unbound.",
                    "constraints": "Binding and forecasting stay with the lead."}
    # Grain, official series, market reads, driver scan, event markets, combination, risk regime, horizon backtest and
    # panel slices stay on the tool list. The planner calls them when this question needs them.
    return None


TARGET_TOOLS = ("backtest_series", "timesfm_forecast", "control_lab", "forecast_report")
SPX_GOAL = re.compile(r"s\s*&\s*p\s*500|\bspx\b|\bsp500\b|\^gspc\b", re.I)
GOLD_GOAL = re.compile(r"\bgold\b|\bxau\b|\bgc=f\b", re.I)
SCAN_HORIZON_CAP = 64


def _target_source(history: list[dict]) -> tuple[dict, int | None] | None:
    """The source {run_id, file[, name]} and horizon of the newest successful call that scored or forecast one saved series."""
    for h in reversed(contracts.with_delegated(history)):
        if not isinstance(h, dict) or h.get("kind") != "tool" or h.get("tool") not in TARGET_TOOLS or h.get("error"):
            continue
        a = h.get("args") if isinstance(h.get("args"), dict) else {}
        src = a.get("source")
        if isinstance(src, dict) and isinstance(src.get("run_id"), str):
            hz = a.get("horizon")
            return {k: src[k] for k in ("run_id", "file", "name") if k in src}, (hz if isinstance(hz, int) else None)
    return None


def _benchmark_kind(goal: str, domain: str) -> str | None:
    from prophet_agent.research import driver_families as dfam
    if domain == "policy_rate" and dfam.place_of(goal) == "Australia":
        return "au_cash_rate"
    if domain == "equity_index" and SPX_GOAL.search(goal):
        return "vix"
    if domain == "precious_metal" and GOLD_GOAL.search(goal):
        return "gvz"
    return None


# The IMF projections read for a macro target: the target's own indicator first, then its main drivers.
OUTLOOK_INDICATORS = {"labour_market": ("LUR", "NGDP_RPCH", "PCPIPCH"), "policy_rate": ("PCPIPCH", "NGDP_RPCH", "LUR")}
OUTLOOK_PLACES = ("Australia", "Vietnam", "United States", "United Kingdom", "China", "Japan")


def _market_driver_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """The market benchmark and the driver scan, run by the harness once each for a market or macro target (owner decision
    2026-11-28, after round 20261128-110827: AUUNEMP refused 17 finishes and SPX 3 without scoring a driver or reading the
    market's own pricing, though the blocking checks named both every time). The benchmark runs as soon as it can (a cash
    rate path needs no level; a VIX or GVZ range needs the target's last value); the scan once a series has been backtested
    or forecast, on that series and its horizon. A call made earlier, by the model or a sub-agent, is not made again."""
    from prophet_agent.research import driver_families as dfam
    domain = dfam.detect(goal or "")
    if domain not in prediction_quality.DRIVEN_DOMAINS:
        return None
    made = {h.get("tool") for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"}
    target = _target_source(history)
    kind = _benchmark_kind(goal, domain)
    if kind and "market_benchmark" in tools and "market_benchmark" not in made and (kind == "au_cash_rate" or target):
        args: dict[str, Any] = {"kind": kind}
        if kind != "au_cash_rate" and target:
            from prophet_agent.tools.series_io import resolve_series
            try:
                named = resolve_series({"source": target[0]})
                if len(named) == 1 and len(named[0][1]) and float(named[0][1][-1]) > 0:
                    args["level"] = round(float(named[0][1][-1]), 4)
            except (ValueError, OSError):
                pass
        return {"action": "call_tool", "tool": "market_benchmark", "args": args, "auto": "market",
                "rationale": "the harness reads what the market prices for this target before the answer is written"}
    outlook = OUTLOOK_INDICATORS.get(domain)
    place = dfam.place_of(goal)
    if outlook and "official_outlook" in tools and "official_outlook" not in made and place in OUTLOOK_PLACES:
        # Audit of eleven rounds (2026-11-30): the unemployment and cash-rate missions wrote "IMF WEO" and "RBA SMP" paths
        # from memory when their guessed pages failed. The official projection is read once, keyless, and cited.
        return {"action": "call_tool", "tool": "official_outlook", "auto": "outlook",
                "args": {"country": place, "indicators": list(outlook)},
                "rationale": "the harness reads the official projections for this economy before the answer is written"}
    if "event_calendar" in tools and "event_calendar" not in made:
        # Mission 11: the dated events ahead (central-bank meetings, releases, budgets, elections, trade deadlines) are read
        # once from the versioned calendar, so scenarios name events with sources instead of each run searching for them.
        from prophet_agent import events as event_calendar
        if event_calendar.target_of(domain, place) is not None:
            return {"action": "call_tool", "tool": "event_calendar", "auto": "events", "args": {"goal": goal},
                    "rationale": "the harness reads the dated events ahead for this target before the answer is written"}
    if "recession_probability" in tools and "recession_probability" not in made:
        # Mission 11 (M11-4): a recession or credit-stress scenario takes its probability from a model with a record, not
        # judgement; the harness reads it once for the targets a US downturn moves.
        from prophet_agent import events as event_calendar
        if event_calendar.target_of(domain, place) in ("SPX", "GOLD", "AURATE", "AUUNEMP"):
            return {"action": "call_tool", "tool": "recession_probability", "auto": "recession", "args": {},
                    "rationale": "the harness estimates the recession probability a scenario would otherwise take as judgement"}
    if target and "driver_scan" in tools and "driver_scan" not in made:
        horizon = min(target[1] or 12, SCAN_HORIZON_CAP)
        return {"action": "call_tool", "tool": "driver_scan", "auto": "drivers",
                "args": {"source": target[0], "goal": goal, "horizon": max(1, horizon)},
                "rationale": "the harness scores the domain's named outside drivers against the target series"}
    return None


def _markets_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """Read what traded event contracts price for the target, once per query (Mission 11). Traded contracts give the decision,
    recession and title-race probabilities that no keyless futures or bookmaker page does. A query already made, even one that
    failed, is not made again; a target with no query (Vietnam) makes none."""
    if "prediction_markets" not in tools:
        return None
    from prophet_agent import events as event_calendar
    from prophet_agent.research import driver_families as dfam
    target = event_calendar.target_of(dfam.detect(goal or ""), dfam.place_of(goal or ""))
    done = {(str((h.get("args") or {}).get("query")), str((h.get("args") or {}).get("venue") or "polymarket"))
            for h in contracts.with_delegated(history)
            if isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") == "prediction_markets"
            and isinstance(h.get("args"), dict)}
    for entry in MARKET_QUERIES.get(target or "", ()):
        q, words = entry[0], entry[1]
        venue = entry[2] if len(entry) > 2 else "polymarket"
        if (q, venue) not in done:
            args = ({"query": q, "venue": "kalshi", "max_events": 2} if venue == "kalshi"
                    else {"query": q, "title_has": list(words), "max_events": 6})
            return {"action": "call_tool", "tool": "prediction_markets", "auto": "markets", "args": args,
                    "rationale": "the harness reads what traded event contracts price for this target before the answer is written"}
    return None


# What the harness asks the event markets, by panel target (Mission 11). A target with no liquid market returns nothing, which the
# answer states by leaving the block out.
MARKET_QUERIES = {"AURATE": (("Reserve Bank of Australia decision", ("reserve bank of australia", "rba")),),
                  "AUUNEMP": (("Reserve Bank of Australia decision", ("reserve bank of australia", "rba")),),
                  "SPX": (("US recession", ("recession",)), ("S&P 500 close end of", ("s&p 500", "spx")),
                          ("fed funds rate", (), "kalshi"), ("s&p 500 year end", (), "kalshi"), ("recession", (), "kalshi")),
                  "GOLD": (("US recession", ("recession",)), ("gold price", ("gold",)),
                           ("fed funds rate", (), "kalshi"), ("recession", (), "kalshi")),
                  "EPL": (("English Premier League winner", ("champion", "winner")),)}


LEAGUE_CODES = ((re.compile(r"premier league|\bepl\b", re.I), "E0"), (re.compile(r"\bchampionship\b", re.I), "E1"),
                (re.compile(r"la liga", re.I), "SP1"), (re.compile(r"bundesliga", re.I), "D1"),
                (re.compile(r"serie a\b", re.I), "I1"), (re.compile(r"ligue 1\b", re.I), "F1"))


def _league_backtest_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """The season simulator scored on the league's past seasons, run once by the harness for a football league-table goal
    (Mission 10, owner review 2026-11-28: an EPL table was quoted with no measure of how far a final table is usually out).
    Runs once a mission, before the simulation, so the answer can state the error beside the table."""
    if "league_backtest" not in tools:
        return None
    made = {h.get("tool") for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"}
    if "league_backtest" in made:
        return None
    # 2026-12-23: the research plan's catalogue decides whether this is a league question, not a league word in the goal ("EPL
    # ticket demand" forced a league table backtest). A mission with no plan falls back to the catalogue the words match.
    if driver_families.detect(goal or "") != "sports_league":
        return None
    code = next((c for rx, c in LEAGUE_CODES if rx.search(goal or "")), None)
    if code is None:
        return None
    return {"action": "call_tool", "tool": "league_backtest", "auto": "league_backtest", "args": {"league": code},
            "rationale": "the harness scores the season model's final table on the league's past seasons"}


def _official_series_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """An official series the harness assembles once, before any search, when the goal names one (Mission 10, M10-4):
    Vietnam's unemployment rate comes from the statistics office's quarterly releases, not a series that ends in 2024."""
    if "official_series" not in tools:
        return None
    from prophet_agent.research import driver_families as dfam
    domain = dfam.detect(goal or "")
    if domain == "labour_market" and dfam.place_of(goal or "") == "Vietnam":
        series, why = "vn_unemployment_quarterly", "the harness assembles the statistics office's quarterly rate, the latest published figures"
    elif domain == "equity_index" and SP500_GOAL.search(goal or ""):
        # Round 20261129-163137 (SPX): FRED's ten years gave 121 months, too few to calibrate a 24-month band.
        series, why = "sp500_monthly_long", "the harness assembles the S&P 500 monthly from 1871 so the backtest has past windows"
    else:
        return None
    made = {h.get("tool") for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"}
    if "official_series" in made:
        return None
    return {"action": "call_tool", "tool": "official_series", "auto": "official_series",
            "args": {"series": series}, "rationale": why}


SP500_GOAL = re.compile(r"\bS\s*&\s*P\s*500\b|\bS&P500\b|\bSPX\b|\^GSPC", re.I)


GRAIN_MARK = "# harness: grain"
GRAIN_RULE = {"monthly": ("MS", 30.4), "quarterly": ("QS", 91.3), "weekly": ("W-FRI", 7.0), "yearly": ("YS", 365.25)}
LEVEL_DOMAINS = ("equity_index", "precious_metal", "commodity", "currency", "policy_rate", "inflation", "growth", "bond_yield",
                 "housing", "crypto", "single_stock")
GRAIN_CODE = '''{mark}
import json
import prophet_lib as pl

s = pl.load_series("in/carried/{fname}")
if isinstance(s, dict):
    s = s[{name!r}] if {name!r} in s else next(iter(s.values()))
s = s.dropna().sort_index()
g = s.resample("{rule}").last().dropna()          # the value at the end of each period: a close, or the rate in force
pl.save_series(g, "out/series_{grain}.json", name={label!r})
print(json.dumps({{"grain": "{grain}", "points": len(g), "from": str(g.index[0].date()), "to": str(g.index[-1].date()),
                  "last_value": float(g.iloc[-1]), "last_source_day": str(s.index[-1].date()),
                  "source_points": len(s)}}))
print("The last period holds the data up to %s only. Forecast out/series_{grain}.json from this run (source = this run id "
      "and that file) in {grain} periods; the finer series is not the grain the forecast is reported in." % s.index[-1].date())
'''


def _grain_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """The target series resampled once to the grain the forecast is reported in, by the harness.

    Round 20261128-125459: SPX was asked for "month by month over the next 2 years" and built a 42-step and a 504-step daily
    pack before a monthly one, then spent its budget; the grain check refuses daily packs only at finish. AURATE was asked
    for five years of a daily cash rate, hit the 512-step limit and delivered two years. Logic: once a saved series has been
    backtested or forecast, when its median step is finer than the grain the goal names (monthly, quarterly, weekly, yearly),
    or the target is a policy rate kept daily, and the domain is a level (a price, an index, a rate), sandbox_python takes
    the value at the end of each period and saves out/series_<grain>.json. Runs once a mission; flows and other domains are
    left to the planner, because the aggregation (sum or mean) depends on what the series counts."""
    if "sandbox_python" not in tools:
        return None
    from prophet_agent.research import driver_families as dfam
    domain = dfam.detect(goal or "")
    if domain not in LEVEL_DOMAINS:
        return None
    flat = [h for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"]
    if any(h.get("tool") == "sandbox_python" and GRAIN_MARK in str((h.get("args") or {}).get("code") or "") for h in flat):
        return None
    asked = [name for name, pattern, _ in prediction_quality._GRAINS if pattern.search(goal or "")]
    grain = asked[0] if len(asked) == 1 else ("monthly" if domain == "policy_rate" and not asked else None)
    if grain is None or grain not in GRAIN_RULE:
        return None
    target = _target_source(history)
    if target is None or not isinstance(target[0].get("file"), str):
        return None
    from datetime import date as _date
    from prophet_agent.tools.series_io import resolve_series, run_dates
    try:
        named = resolve_series({"source": target[0]})
        dates = run_dates({"source": target[0]}, named[0][0]) if len(named) == 1 else None
    except (ValueError, OSError):
        return None
    if not dates or len(dates) < 3:
        return None
    days = sorted((_date.fromisoformat(str(b)[:10]) - _date.fromisoformat(str(a)[:10])).days for a, b in zip(dates, dates[1:]))
    rule, period = GRAIN_RULE[grain]
    if days[len(days) // 2] >= 0.8 * period:
        return None
    name = named[0][0]
    code = GRAIN_CODE.format(mark=GRAIN_MARK, fname=target[0]["file"].split("/")[-1], name=target[0].get("name") or name,
                             rule=rule, grain=grain, label=str(target[0].get("name") or name))
    return {"action": "call_tool", "tool": "sandbox_python", "auto": "grain",
            "args": {"code": code, "carry": [{"run_id": target[0]["run_id"], "file": target[0]["file"]}],
                     "name": f"Resample the target to {grain} periods"},
            "rationale": f"the forecast is reported in {grain} periods and the saved series steps every "
                         f"{days[len(days) // 2]} days; the harness takes the value at the end of each period"}


def _grain_source(flat: list[dict]) -> dict | None:
    """{run_id, file} of the series the harness resampled to the goal's grain (_grain_step), or None."""
    for h in flat:
        if h.get("tool") != "sandbox_python" or h.get("error") or GRAIN_MARK not in str((h.get("args") or {}).get("code") or ""):
            continue
        res = h.get("result") if isinstance(h.get("result"), dict) else {}
        paths = [str(o.get("path") or "") if isinstance(o, dict) else str(o).split(" ")[0] for o in res.get("outputs") or []]
        made = [p for p in paths if p.startswith("out/series_")]
        if res.get("ok") is not False and made and RUN_ID_RE.match(str(res.get("run_id") or "")):
            return {"run_id": res["run_id"], "file": made[0]}
    return None


RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
FORECAST_TOOLS = ("forecast_report", "timesfm_forecast")
CARRIED_CONTROL = ("past_covariates", "future_covariates", "context_points", "ignore_ranges", "season")


def _horizon_backtest_step(history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """A backtest at the horizon of the newest forecast, run by the harness once when no backtest covers it.

    Round 20261128-125459: GOLD's data ended four months before the run, so its 12-month forecast ran 16 periods and the
    baseline check held every finish ("no backtest covers that horizon (backtests ran at [12])"); AUUNEMP the same at 25
    against 24. The repair is one deterministic call: backtest_series on the forecast's own source and horizon, with the
    drivers and context it used. A call already made at that horizon on that source (even a failed one) is not repeated."""
    if "backtest_series" not in tools:
        return None
    flat = [h for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"]
    def usable(h: dict, tools_: tuple) -> bool:
        return (h.get("tool") in tools_ and not h.get("error") and isinstance(h.get("args"), dict)
                and isinstance((h["args"].get("source") or None), dict)
                and isinstance(h["args"].get("horizon"), int) and not isinstance(h["args"].get("horizon"), bool))
    fc = next((h for h in reversed(flat) if usable(h, FORECAST_TOOLS)), None)
    # Round 20261128-201606 (GOLD): the lead backtested the saved series (backtest_series, horizon 12), its driver scan was
    # refused, and it stalled on sandbox errors before any forecast; the mission ended with no forecast at all. A finished
    # backtest of a saved series names the source and horizon as well as a forecast does.
    fc = fc or next((h for h in reversed(flat) if usable(h, ("backtest_series",))), None)
    if fc is None:
        return None
    a = fc["args"]
    horizon, src = a["horizon"], a["source"]
    # Round 20261130-204224 (VNUNEMP): forecast_report lengthened the 24-month request to 25 steps so the path reaches the end
    # of the asked window; the record said 25, the call said 24, the backtest ran at 24 and the baseline check held the finish.
    # The harness backtests at the horizon the pack delivered.
    rec = contracts._forecast_record(fc)
    delivered = contracts._delivered_horizon(rec) if isinstance(rec, dict) else None
    if isinstance(delivered, int) and not isinstance(delivered, bool) and delivered > horizon:
        horizon = delivered
    for h in flat:
        if h.get("tool") != "backtest_series" or not isinstance(h.get("args"), dict):
            continue
        hz = h["args"].get("horizon")
        if not isinstance(hz, int):
            continue
        if (not h.get("error") and hz >= horizon) or (hz == horizon and h["args"].get("source") == src):
            return None
    args = {"source": src, "horizon": horizon, **{k: a[k] for k in CARRIED_CONTROL if k in a}}
    return {"action": "call_tool", "tool": "backtest_series", "auto": "horizon", "args": args,
            "rationale": f"the forecast runs {horizon} periods ahead and no backtest covers that horizon; the harness "
                         "backtests the same series at it"}


def _combination_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """The backtest-weighted combination, run by the harness once per forecast source and horizon (Mission 10, owner decision
    2026-11-28, "earn it on backtest"): TimesFM, the simple rules and the domain's market and structural candidates are scored
    on the same origins, and the pack draws their combination. A ledger audit found every delivered centre came from the
    target's own history while the market path and the drivers never competed. Runs for the driven domains (rates, labour,
    prices, indices) once a forecast of a saved series exists; a call already made on that source and horizon is not repeated."""
    if "forecast_report" not in tools:
        return None
    from prophet_agent.research import driver_families as dfam
    if dfam.detect(goal or "") not in prediction_quality.DRIVEN_DOMAINS:
        return None
    flat = [h for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"]
    def usable(h: dict, tools_: tuple) -> bool:
        return (h.get("tool") in tools_ and not h.get("error") and isinstance(h.get("args"), dict)
                and isinstance((h["args"].get("source") or None), dict)
                and isinstance(h["args"].get("horizon"), int) and not isinstance(h["args"].get("horizon"), bool))
    # Round 20261129-111603 (SPX): the harness resampled the daily close to months, then ran the combination twice on the
    # daily driver file (504 and 24 trading days) because the newest forecast and backtest were still daily. Once the
    # harness has built the grain series, only a forecast or backtest of that file names the combination's source.
    grain = _grain_source(flat)
    def on_grain(h: dict) -> bool:
        s_ = h["args"]["source"]
        return grain is None or (s_.get("run_id") == grain["run_id"] and str(s_.get("file") or "") == grain["file"])
    fc = next((h for h in reversed(flat) if usable(h, FORECAST_TOOLS) and on_grain(h)), None)
    # Round 20261128-201606 (GOLD): the lead backtested the saved series (backtest_series, horizon 12), its driver scan was
    # refused, and it stalled on sandbox errors before any forecast; the mission ended with no forecast at all. A finished
    # backtest of a saved series names the source and horizon as well as a forecast does.
    fc = fc or next((h for h in reversed(flat) if usable(h, ("backtest_series",)) and on_grain(h)), None)
    if fc is None:
        return None
    a = fc["args"]
    source = a["source"]
    # An adopted driver reaches the forecast (M10-5): the driver scan saved the target with its adopted drivers, and the
    # combination on that file adds TimesFM with them as a candidate.
    def same_file(x: Any, y: Any) -> bool:
        return (isinstance(x, dict) and isinstance(y, dict) and x.get("run_id") == y.get("run_id")
                and str(x.get("file") or "out/series.json") == str(y.get("file") or "out/series.json"))
    for h in reversed(flat):
        res = contracts._ok_result(h, "driver_scan")
        use = res.get("use") if isinstance(res, dict) else None
        # Only a driver file built from the series being forecast: round 20261128-222642 (SPX) scanned the daily close,
        # forecast the monthly series, and the combination ran 24 steps on the daily driver file (24 trading days, not
        # 24 months).
        scanned = (h.get("args") or {}).get("source") if isinstance(h.get("args"), dict) else None
        if not same_file(scanned, a["source"]):
            continue
        if isinstance(use, dict) and isinstance(use.get("source"), dict) and use.get("points", 0) >= 60:
            source = {k: use["source"][k] for k in ("run_id", "file", "name") if k in use["source"]}
            break
    for h in flat:
        b = h.get("args") if isinstance(h.get("args"), dict) else {}
        if (h.get("tool") == "forecast_report" and b.get("centre") == "combination" and b.get("source") in (source, a["source"])
                and b.get("horizon") == a["horizon"]):
            return None
    args = {"source": source, "horizon": a["horizon"], "centre": "combination", "goal": goal,
            "title": str(a.get("title") or "Forecast")[:80]}
    return {"action": "call_tool", "tool": "forecast_report", "auto": "combination", "args": args,
            "rationale": "the harness scores every candidate (TimesFM, the rules, the market and structural models) on the "
                         "same origins and draws their backtest-weighted combination"}


def _risk_regime_step(goal: str, history: list[dict], tools: dict[str, Tool]) -> dict | None:
    """risk_regime once per mission, after the combination (Mission 10 batch 2): geopolitical and policy risk today and the
    target's measured moves after past spikes, so the answer states the regime and scenario shifts can cite a measurement.
    Runs for the driven domains on the combination's source and horizon; never repeated."""
    if "risk_regime" not in tools:
        return None
    from prophet_agent.research import driver_families as dfam
    if dfam.detect(goal or "") not in prediction_quality.DRIVEN_DOMAINS:
        return None
    flat = [h for h in contracts.with_delegated(history) if isinstance(h, dict) and h.get("kind") == "tool"]
    if any(h.get("tool") == "risk_regime" for h in flat):
        return None
    comb = next((h for h in reversed(flat) if h.get("tool") == "forecast_report" and not h.get("error")
                 and isinstance(h.get("args"), dict) and h["args"].get("centre") == "combination"
                 and isinstance(h["args"].get("source"), dict) and isinstance(h["args"].get("horizon"), int)), None)
    if comb is None:
        return None
    args = {"source": comb["args"]["source"], "horizon": comb["args"]["horizon"], "goal": goal}
    return {"action": "call_tool", "tool": "risk_regime", "auto": "risk", "args": args,
            "rationale": "the harness reads geopolitical and policy risk today and measures how the target moved after "
                         "past risk spikes"}


def _state_card(history: list[dict]) -> str:
    """A short card of where the work stands, rebuilt from the evidence on every step so compaction can never drop it: the
    newest file of each kind with the run that wrote it (to pass in carry), the backtest verdict, and the sub-agents' reports.
    Live, missions reloaded the raw file in 38 of 40 cells and never carried a result, and one re-ran its whole pipeline to
    find a file it had already written."""
    newest: dict[str, str] = {}
    for run, paths in _runs_with_outputs(history):
        for p in paths:
            newest[p] = run
    lines = []
    if newest:
        keep = sorted(newest.items(), key=lambda kv: kv[0])[-12:]
        lines.append("Files you can carry (carry=[{run_id, file}], then open in/carried/<file name>): "
                     + "; ".join(f"{p} from run {r}" for p, r in keep))
    if (saved := _tool_saved_series(history)):
        lines.append("Series saved by tools (pass as source={run_id, file} to backtest_series, calibrate_intervals and "
                     "forecast_report, or carry it): " + "; ".join(saved))
    facts = contracts.trust_facts(history)
    if facts and facts.get("timesfm_mase") is not None:
        lines.append(f"Backtest so far: TimesFM MASE {facts['timesfm_mase']} vs {facts['best_baseline']} {facts['baseline_mase']} "
                     f"({facts.get('verdict') or 'no verdict'}); range coverage {facts.get('backtest_coverage')}.")
    subs = [h for h in history if h.get("kind") == "subagent"]
    for h in subs[-4:]:
        lines.append(f"Sub-agent {h.get('agent_id')} ({h.get('agent_type')}, {h.get('status')}): "
                     + " ".join(str(h.get("answer") or h.get("reason") or "").split())[:300]
                     + (f" Files: {', '.join(h.get('files', [])[:4])}." if h.get("files") else ""))
    return ("State of the work (computed from the evidence):\n- " + "\n- ".join(lines)) if lines else ""


def _tool_saved_series(history: list[dict]) -> list[str]:
    """Series a tool saved itself (official_series, download_market_prices and the like), newest last, at most six.

    Round 20261209-105307 (SPX 2ab20e21): official_series saved 1,872 months of the S&P 500 at step 1 as source
    {run_id, file}. The card listed only sandbox outputs, so once compaction folded step 1 away the lead wrote "we don't have
    the run_id", downloaded FRED's ten years and forecast 121 months, and the finish was refused. A source the tool produced
    (its call had no source of its own) is listed with its span so it survives compaction."""
    out: dict[str, str] = {}
    for h in _with_subagent_steps(history):
        if h.get("kind") != "tool" or h.get("error"):
            continue
        res, args = h.get("result"), h.get("args") or {}
        if not isinstance(res, dict) or "source" in args:
            continue
        src = res.get("source")
        if not (isinstance(src, dict) and isinstance(src.get("run_id"), str) and isinstance(src.get("file"), str)):
            continue
        span = res.get("span") or (f"{res.get('points')} points" if isinstance(res.get("points"), int) else "")
        label = str(args.get("series") or src.get("name") or h.get("tool"))
        # Audit 2026-12-09 E7: a dict keeps a key where it was first set, so a file saved again later kept its early place and
        # could fall outside the newest six. It moves to the end when saved again.
        out.pop(f"{src['run_id']}:{src['file']}", None)
        out[f"{src['run_id']}:{src['file']}"] = (f"{h.get('tool')} {label} = {{run_id: {src['run_id']}, file: {src['file']}}}"
                                                 + (f" ({span})" if span else ""))
    return list(out.values())[-6:]


FOLDED_PLAYBOOKS = 2        # playbooks restated after compaction folded their text out of view
FOLDED_PLAYBOOK_CHARS = 4500


def _folded_playbooks(history: list[dict], memo: Memo) -> str:
    """Bodies of the playbooks whose read has been folded into the memory, newest first (Mission 17, audit: compaction kept six
    short fields of a playbook and the planner was told not to read it again, so its rules were lost). Claude Code
    re-attaches an invoked skill's body after compaction for the same reason. Read from the playbook files; it only feeds
    a planner step, so a replay is unaffected."""
    from prophet_agent.skills import canonical, read_skill
    names: list[str] = []
    for h in reversed(history[:memo.covered]):
        if h.get("kind") == "tool" and h.get("tool") == "analyst_skill" and "result" in h and isinstance(h.get("args"), dict):
            key = canonical(str(h["args"].get("name") or ""))
            if key and key not in names:
                names.append(key)
    blocks = []
    for key in names[:FOLDED_PLAYBOOKS]:
        try:
            body = read_skill(key)
        except KeyError:
            continue
        blocks.append(f"Playbook {key} (restated after compaction):\n" + body[:FOLDED_PLAYBOOK_CHARS])
    return "\n\n".join(blocks)


def _skills_read_note(ctx: Ctx) -> str:
    """The playbooks already read in this mission, from the ledger (compaction drops their text from the view, and a planner that
    cannot see them reads them again: ten of twenty calls in one live run). Replay-safe: it only feeds a planner step."""
    seen: list[str] = []
    for a in ctx.store.tool_args(ctx.mission_id, "analyst_skill"):
        n = a.get("name") if isinstance(a, dict) else None
        if isinstance(n, str) and n not in seen:
            seen.append(n)
    if not seen:
        return ""
    return ("Playbooks already read in this mission: " + ", ".join(seen) + ". Their rules are applied in the work above and recorded in "
            "FOUND and notes; read one again only for an exact threshold you need now, never to refresh your memory.")


def _corrections(history: list[dict]) -> int:
    """Rounds spent sourcing the figures of the current draft. The answer written after the reader's review is a new draft with new
    figures: COFFEE (2026-12-23) had used both rounds before the review, so four rewrites out of four ended partial on figures the
    lead had worked out in its head and was never asked to compute. There is one review, so this adds one more allowance at most."""
    after = max((i for i, h in enumerate(history) if h.get("review")), default=-1) + 1
    return sum(1 for h in history[after:] if h.get("kind") == "evaluation" and h.get("unverified"))


def _failure_text(h: dict) -> str | None:
    """Why a tool step failed, or None when it did not. A tool that raised has ``error``; an analysis cell that crashed
    returns normally with ``ok`` false and a traceback, which is a failure all the same (live: the same KeyError was sent six
    times because only raised errors were counted)."""
    if h.get("error"):
        return str(h["error"])[:200]
    res = h.get("result")
    if isinstance(res, dict) and res.get("ok") is False:
        tail = str(res.get("stderr_tail") or res.get("error") or "the step reported ok=false")
        lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
        return (lines[-1] if lines else "the step reported ok=false")[:200]
    return None


def _error_class(why: str) -> str:
    """The exception name in a failure line ("TypeError: list indices ..." gives "TypeError"). Lines without one give the
    whole line, so two identical unnamed failures still match."""
    head = why.split(":", 1)[0].strip()
    return head if head and " " not in head else why.strip()


def _class_streak(history: list[dict]) -> int:
    """How many of the latest tool calls failed with the same error class as the latest failure (round 4, A3-11)."""
    count, cls = 0, None
    for h in reversed(history):
        if h.get("kind") not in ("tool", "ask_user"):
            continue
        why = _failure_text(h)
        if why is None:
            break
        this = _error_class(why)
        if cls is None:
            cls = this
        if this != cls:
            break
        count += 1
    return count


_MODULE_MISS = re.compile(r"No module named '([A-Za-z_][\w]*)'|module '[\w.]+' has no attribute '([A-Za-z_]\w*)'")


def tool_module_hint(result: Any, names: Any) -> str | None:
    """A sandbox cell that imports, or reads an attribute named after, a tool gets the fix in the observation (round 4,
    A3-11). Live: `import backtest_series` and `prophet_stats.panel_backtest(...)` failed as module lookups."""
    if not isinstance(result, dict):
        return None
    text = str(result.get("stderr_tail") or result.get("stderr") or "")
    for m in _MODULE_MISS.finditer(text):
        name = m.group(1) or m.group(2)
        if name in names:
            return (f"'{name}' is a tool, not a Python module. Call it with call_tool (action call_tool, tool '{name}', "
                    "args as its JSON fields); do not import or call it from sandbox_python.")
    return None


def _failure_streak(history: list[dict]) -> tuple[int, str, str]:
    """How many of the latest tool calls or questions were refused in a row, the latest error, and the kind of step.

    A repeated failure must change the plan. A question the runtime refuses is a failure too: live run 06 sent the same
    refused question 80 times because only tool failures were counted.
    """
    streak, last, kind = 0, "", ""
    for h in reversed(history):
        if h.get("kind") not in ("tool", "ask_user"):
            continue
        why = _failure_text(h)
        if why is None:
            break
        streak += 1
        last = last or why
        kind = kind or str(h["kind"])
    return streak, last, kind


IDLE_CALLS = 8     # calls without a newly ticked checklist item before the planner is told which item to do next
DONE_IDLE_CALLS = 4  # calls after the last item was ticked before the planner is told to finish


def _idle_note(idle: int, items: list[dict]) -> str:
    """After IDLE_CALLS calls with no new checklist item ticked, name the next item. Live (Beijing): about 35 profiling cells
    in a row, each re-checking the last, and the ledger and backtest never ran."""
    nxt = next((it["item"] for it in items if it.get("next")), None) or \
        next((it["item"] for it in items if it.get("status") == "todo"), None)
    if any(it["item"] == contracts.SERIES_ITEM and it.get("status") == "optional" for it in items):
        return ""       # a question researched from the web: the list says nothing about whether the research is finished
    if not nxt and items and idle >= DONE_IDLE_CALLS:
        # Every item ticked and the run goes on (live retail round 9: 7 of 7, then calls until the budget ran out).
        return (f"Every checklist item is ticked and {idle} calls have passed since. You can finish with what is established; "
                "only a figure the answer needs that no tool has printed justifies one more cell (print it as RESULT).")
    if idle < IDLE_CALLS or not nxt:
        return ""
    return (f"No checklist item has been ticked in the last {idle} calls. If those calls taught you something the answer needs, "
            f"carry on. Open items still include: {nxt}. Re-running or re-checking an earlier analysis is not progress.")


SHORT_CALLS_SLACK = 3    # calls beyond one per open checklist item before the run is told to stop exploring


def _short_calls_note(cfg: "GoalConfig", history: list[dict], items: list[dict]) -> str:
    """When the calls left barely cover the open checklist items, say which items to spend them on, in order. Live (WTI): 26
    calls went on analysis cells, the backtest never ran, and the answer had no forecast."""
    if cfg.tool_budget is None:
        return ""
    left = cfg.tool_budget - _calls_used(history)
    open_items = [it["item"] for it in items if it.get("status") == "todo"]
    if not open_items or left > len(open_items) + SHORT_CALLS_SLACK:
        return ""
    return (f"Calls are short: {max(left, 0)} left in this part and {len(open_items)} checklist item(s) open. "
            "These items are still open: " + "; ".join(open_items[:6]) + ".")


def _hand_parsed_file_hint(history: list[dict]) -> str:
    """A KeyError from a cell that parsed a file by hand with json.load names the library loader. Live (SPX c9fb78e2, round
    20261207-193654): the planner read the save_series file with series_data['values'] (the file holds 'series' and 'dates'),
    sent that cell about ten times with small changes, and the stall came from the same mistake, not from the data."""
    for h in reversed(history):
        if h.get("kind") not in ("tool", "ask_user"):
            continue
        why = _failure_text(h)
        if why is None:
            break
        code = str((h.get("args") or {}).get("code", "")) if isinstance(h.get("args"), dict) else ""
        if h.get("tool") == "sandbox_python" and why.startswith("KeyError") and "json.load" in code:
            return (" This cell read a file by hand with json.load. A file the library wrote is read with "
                    "pl.load_series('in/carried/<file name>') after carry=[{'run_id': ..., 'file': 'out/<file name>'}] in the "
                    "sandbox call; its keys are 'series' and 'dates', so a KeyError on another name is the hand parse.")
    return ""


def _budget_note(i: int, cfg: "GoalConfig", history: list[dict]) -> str:
    left = cfg.end - i
    if cfg.tool_budget is not None:
        left = min(left, cfg.tool_budget - _calls_used(history))
    note = f"Budget: step {i + 1} of this part of the work; {max(left, 0)} steps left in it."
    streak, err, kind = _failure_streak(history)
    same = _class_streak(history)
    if streak >= 2 and kind == "ask_user":
        note += (f" The last {streak} questions were refused ({err}). The same question is still refused. "
                 "A corrected shape, or deciding without asking and saying what you assumed, remains available.")
    elif same >= 2 or streak >= 3:
        # Round 4, A3-11: the probe is due at two failures of one error class, not three (live retail: three TypeErrors in a
        # row before any probe). A streak of three of mixed classes keeps the probe too.
        count = same if same >= 2 else streak
        note += (f" The last {count} calls failed in a row ({err}). A small cell that only prints the structure that failed "
                 "(print(type(x)); print(list(x)[:20]) or x.keys()) remains available, as does keeping the part that worked "
                 "in a separate cell so it is not re-run.")
        note += _hand_parsed_file_hint(history)
    elif streak >= 2:
        note += (f" The last {streak} calls failed ({err}). Other arguments, another approach, or a question to the person "
                 "remain available.")
    if left <= 2:
        note += " A finish with what is established, naming what is missing, stays on offer."
    return note


def _plan_messages(goal: str, tools: dict[str, Tool], history: list[dict], memo: Memo, context: str = "",
                   budget: str = "") -> list[dict]:
    # Stable head first (instructions, tools, goal, context, memo), volatile tail last: the prefix cache reuses the head.
    system = prompts.current("planner").text
    from prophet_agent.runtime.capabilities import tool_lines
    listing = tool_lines(tools, history) if "load_tools" in tools else _tool_lines(tools)
    live = _live_context(tools)
    from prophet_agent.runtime.notes import prompt_block
    steer = prompt_block()      # notes the person sent mid-run; "" for a run without any, so its prompt is unchanged
    user = (f"Goal:\n{goal}\n\n{context + chr(10) + chr(10) if context else ''}Available tools:\n{listing}\n\n"
            + (f"{live}\n\n" if live else "")
            + f"{_evidence_block(history, memo)}" + (f"\n\n{budget}" if budget else "")
            + (f"\n\n{steer}" if steer else ""))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _live_context(tools: dict[str, Tool], max_chars: int = 4000) -> str:
    """Text tools publish for the planner each turn (``Tool.context``), such as the workspace index. It is rebuilt from storage
    on every call, so it does not depend on what compaction kept (Codex re-inserts its AGENTS.md context after compaction for the
    same reason). A tool whose context fails is left out rather than stopping the plan."""
    blocks = []
    for name in sorted(tools):
        fn = getattr(tools[name], "context", None)
        if fn is None:
            continue
        try:
            text = fn()
        except Exception:  # noqa: BLE001 - live context is advisory
            continue
        if text:
            blocks.append(str(text)[:max_chars])
    return "\n\n".join(blocks)


MAX_ASKED = 5


def asked_questions(goal: str) -> list[str]:
    """The questions the person wrote in the goal, in their order: each sentence that ends with a question mark.

    Live retail_biz (2026-11-23): "Sales feel like they've been slipping lately. Is that real, or just the usual ups and
    downs? And what should I expect for next month?" The answer was a forecast report and never said whether the slip was
    real. Questions a person asks are what the answer is judged by first."""
    units = re.split(r"(?<=[.!?])\s+", " ".join((goal or "").split()))
    return [u.strip()[:200] for u in units if u.strip().endswith("?")][:MAX_ASKED]


def _asked_block(goal: str, for_whom: str) -> str:
    qs = asked_questions(goal)
    if not qs:
        return ""
    listed = "\n".join(f"{n}. {q}" for n, q in enumerate(qs, 1))
    if for_whom == "evaluator":
        return ("\n\nThe person asked these questions. The goal is met only when the evidence answers each one directly "
                "(a yes or no, a number, or a plain statement), not only the forecast around it:\n" + listed)
    if for_whom == "composer":
        return ("\n\nThe person asked these questions. Open the answer by answering each one directly, in their order and in "
                "plain words, from the evidence; say so when the evidence cannot answer one. When the evidence contradicts "
                "a question's premise (the person says sales are slipping and the measured change is a rise), say that "
                "first, in those words, before any verdict:\n" + listed)
    return "Questions the person asked (the answer must address each one with evidence):\n" + listed


def _health_pin(history: list[dict]) -> str:
    """The stored health verdict, pinned so the evaluator cannot invent one from the finish note.

    SciRes-20261124-124543: the judge read the 400-character rationale and applied the flat_expected
    level sentence to a check verdict. The verdict field is the fact. The rationale is not the answer.
    """
    verdict = _stored_health_verdict(history)
    if not verdict:
        return ""
    return (f"Stored forecast health verdict: {verdict}. Judge this field. Do not read a different verdict from the "
            "causes text or from the finish rationale. The finish rationale is not the answer. The level sentence is "
            "required only when this verdict is flat_expected.\n\n")


def lane_gaps(history: list[dict]) -> list[tuple[str, str]]:
    """(lane name, its report's opening) for each research lane whose own report says it found nothing. Order of the history;
    one row per lane name.

    2026-12-23: decided by the report's structured fields, not by the words of its prose. The lane's status is "not_met" when
    its own steps made no progress (runtime/goal.py sub-agent report), and "failed" when it raised. A lane with findings or
    figures in its report is not pinned, and a "partial" lane is never pinned: it did work the lead can use. A report with no
    status is not pinned at all."""
    seen: dict[str, str] = {}
    for h in history:
        if not isinstance(h, dict) or h.get("kind") != "subagent" or h.get("status") not in ("not_met", "failed"):
            continue
        if h.get("findings") or h.get("figures"):
            continue
        text = " ".join(str(h.get("answer") or h.get("reason") or "").split())
        seen[str(h.get("name") or h.get("agent_id") or "lane")] = text[:200]
    return list(seen.items())


def _lane_gaps_pin(history: list[dict]) -> str:
    """Research lanes that searched and found nothing, pinned for the evaluator as research done.

    Motivation (round 20261130-153905, EPL): the outright-odds and injury lanes reported bot checks and no usable pages. The
    lead's finish was refused three times for "lanes remain not_met" and the driver map not holding them, and the mission ended
    partial although the forecast was complete. The evaluator prompt already says that research that found nothing is done;
    the lane digest showed only a status, so the rule did not meet the fact. The reports' own words are pinned here."""
    gaps = lane_gaps(history)
    if not gaps:
        return ""
    return ("Research lanes that searched and reported finding nothing usable. This research is done: the answer is met on "
            "these points when it names each family, says it was searched and not found, and uses no figure for it. Do not "
            "return not_met because these lanes are not_met or because the driver map lacks them:\n"
            + "\n".join(f"- {n}: {w}" for n, w in gaps[:8]) + "\n\n")


def _league_pin(history: list[dict]) -> str:
    """What the harness writes into a league answer after the composer, pinned for the evaluator.

    Motivation (live round 20261130-163155, EPL): the lead's finish was judged "not settled" for a missing observed standings
    table, a missing separation of observed and derived tables, and missing points paths, although the harness appends the
    observed table (from the played results), the simulated table of every club and the paths file from the stored
    simulation. The evaluator saw none of them in the draft. Logic: with a successful season simulation, say what is written
    by code, from which stored fields, so the draft is not refused for leaving them out."""
    from prophet_agent.runtime import league_table
    full = league_table.newest_season(history)
    if not full:
        return ""
    st = full.get("settings") if isinstance(full.get("settings"), dict) else {}
    played = st.get("n_played")
    paths = "points_paths" in full
    return ("The harness writes these into the answer after the draft, from the stored simulation, so the draft need not carry "
            "them and is not unmet for leaving them out: an observed standings table computed from the "
            f"{played if isinstance(played, int) else 'played'} results of this season (clearly labelled observed), a separate "
            "simulated table of every club with title, top-places and relegation probabilities, "
            + ("and the simulated points path of each club (league_paths.csv/png/svg). " if paths else "")
            + "Judge the draft on its own words, its sources and its stated limits.\n\n"
            # Round 20261203-124258 (EPL): the evaluator was told this and still refused the same finish six times for "no observed
            # table, no simulated table", then the run ended partial. The tables themselves are put before it, as they will stand.
            + "The tables as the harness will write them (verbatim):\n" + league_table.table_markdown(history)[:7000] + "\n\n")


def _answer_channel(history: list[dict]) -> str:
    """The text the evaluator judges. It is built from the stored verdict, not from the finish note."""
    verdict = _stored_health_verdict(history)
    if not verdict:
        return ""
    if verdict == "flat_expected":
        line = "The centre line is a level because the history shows no repeating pattern."
    else:
        line = "The level sentence is not required for this verdict."
    return (f"Answer under test (judge this text, not the finish rationale): The health verdict is {verdict}. "
            f"{line}\n\n")


def _pack_pin(history: list[dict], goal: str = "") -> str:
    """The delivered forecast's stored facts (prediction_quality.pack_facts), pinned so compaction cannot drop them."""
    facts = prediction_quality.pack_facts(history, goal)
    return ("Stored facts of the delivered forecast (taken from the stored results; they hold even when the steps that "
            "produced them were folded into the summary below):\n" + facts + "\n\n") if facts else ""


SUB_EVAL_NOTE = (
    "\n\nYou are judging a sub-agent's report to a lead agent, not a final answer. A brief is met when the findings it asked for "
    "are there with their sources, and when what is missing is a limit of access that the sub-agent named after real tries: a site "
    "that answers a bot check or a login, a paid feed, a figure no source publishes, or a search that returned nothing on several "
    "wordings. Judge met then, and list what could not be established in findings. Judge not_met only when a step that could "
    "still work was not tried, and name that step. Whatever the verdict, put what the sub-agent did establish in findings, each "
    "with the figure, unit, date and source its own calls printed, and list those figures in figures: the lead reads them even "
    "when the brief is not met (round 20261204-164153: 17 of 17 lanes stopped short and the lead received no finding from any)."
    " When you judge not_met, set untried_step to the one call that could still close the gap: tool is a tool name the "
    "sub-agent has, what is the query, page or computation. A not_met naming a call the evidence shows was already made is "
    "read as met with the gap listed as a limit; one with no untried_step sends the sub-agent back once, then is read so."
    " The brief lists done-when criteria C1, C2 ...: in criteria, mark each id met, not_met or unavailable, and in evidence "
    "name the evidence steps that show it (\"steps 4, 7\"). met needs a successful call of the sub-agent's own; unavailable "
    "needs the calls that tried. A mark without steps is read as open."
)


SETTLED_FROM = 16      # the first evaluator prompt version that is given the settled facts
SETTLED_HEADER = "Settled by the checks (measured by code on the written answer below and the stored results):"


def evaluator_reads_settled(version: str | None = None) -> bool:
    """Whether the evaluator prompt in use (or ``version``) is one that is given the settled facts."""
    m = re.search(r"\.v(\d+)$", version or prompts.CURRENT["evaluator"])
    return bool(m) and int(m.group(1)) >= SETTLED_FROM


def settled_facts(draft: str, history: list[dict], goal: str, today: str | None = None, *, run_root: Any = SANDBOX_ROOT,
                  pages: list[dict] | None = None) -> str:
    """The settled checks as the block the evaluator reads (see ``settled_checks``), or "" when none settled."""
    lines = [f"- {name}: {detail}" for name, detail in
             settled_checks(draft, history, goal, today, run_root=run_root, pages=pages).items()]
    return SETTLED_HEADER + "\n" + "\n".join(lines) if lines else ""


def settled_checks(draft: str, history: list[dict], goal: str, today: str | None = None, *, run_root: Any = SANDBOX_ROOT,
                   pages: list[dict] | None = None) -> dict[str, str]:
    """The checks that passed on a written answer, as one block the evaluator is given as settled, or "" when none did.

    The architecture review of 2026-12-12: the evaluator re-judged facts the checks own and contradicted them. Round
    20261212-174739 (AURATE): it refused "1.71% to 7.63%" for the pack's 1.7119 and 7.6259 although the figure check and
    answer_ranges_match_pack had both passed on that very draft, and v15 already said rounding matches; the run ended partial.
    A rule in the prompt did not bind it, so the measured outcome goes in its input. Only blocking checks that passed on
    every call are listed (a failed one is the planner's work, given to it by the loop), plus the figure check and the
    sections code appends after the verdict. A check that raises lists nothing for itself."""
    return judge_facts(draft, history, goal, today, run_root=run_root, pages=pages)[0]


ADVICE_HEADER = ("Notes from automatic checks (advice, not findings). Each reads wording, topic coverage or counts by rule and can be "
                 "wrong. Decide for yourself whether it matters for what was asked; it is no reason to refuse on its own:")


def advice_block(notes: list[dict]) -> str:
    """The failing advisory checks as the block the evaluator weighs, or "" when there are none."""
    lines = [f"- {' '.join(str(c.get('detail') or '').split())[:420]} [{c.get('name')}]" for c in notes]
    return ADVICE_HEADER + "\n" + "\n".join(lines) if lines else ""


def judge_facts(draft: str, history: list[dict], goal: str, today: str | None = None, *, run_root: Any = SANDBOX_ROOT,
                pages: list[dict] | None = None) -> tuple[dict[str, str], list[dict]]:
    """(settled facts, advisory notes) from one run of the checks on a written answer: see ``settled_checks`` and
    contracts.ADVISORY_CHECKS."""
    checks: list[dict] = []
    for run in (lambda: prediction_quality.prediction_checks(history, goal, draft),
                lambda: contracts.check_answer(draft, history, run_root=run_root, goal=goal),
                lambda: contracts.check_evidence(history, run_root=run_root)):
        try:
            checks += [c for c in run() if isinstance(c, dict)]
        except Exception:                          # noqa: BLE001 - a check that raises settles nothing
            continue
    failed = {c.get("name") for c in checks if not c.get("ok")}
    passed: dict[str, str] = {}
    for c in checks:
        if c.get("ok") and c.get("severity") == "block" and c.get("name") not in failed:
            passed.setdefault(str(c["name"]), " ".join(str(c.get("detail") or "").split())[:220])
    out: dict[str, str] = {}
    try:
        if draft.strip() and not unverified(draft, list(history) + list(pages or []), goal, today):
            out["figures"] = ("every figure in the written answer matches a stored result at the precision the answer "
                              "writes it (rounding to fewer decimals is correct)")
    except Exception:                              # noqa: BLE001 - the figure check settles nothing when it raises
        pass
    out.update(passed)
    sections = _code_sections(history, goal)
    if sections:
        out["written by code after your verdict, from the stored results, so not to be asked for"] = "; ".join(sections)
    notes: dict[str, dict] = {}
    for c in checks:
        if not c.get("ok") and c.get("severity") == "note":
            notes.setdefault(str(c.get("name")), c)
    return out, list(notes.values())


def _eval_messages(goal: str, history: list[dict], memo: Memo, context: str = "", sub: bool = False) -> list[dict]:
    system = prompts.current("evaluator").text + (SUB_EVAL_NOTE if sub else "")
    channel = "" if "Written answer to judge:" in (context or "") else _answer_channel(history)
    user = (f"Goal:\n{goal}\n\n{context + chr(10) + chr(10) if context else ''}{_health_pin(history)}"
            f"{_pack_pin(history, goal)}{_lane_gaps_pin(history)}{_league_pin(history)}{channel}{_evidence_block(history, memo)}"
            + _asked_block(goal, "evaluator"))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _judge_finish(ctx: Ctx, brain: Any, goal: str, judged: list[dict], memo: Memo, judge_context: str, eval_schema: dict,
                  key: str, depth: int, *, answer: str | None, checked: dict | None = None) -> dict:
    """The evaluator's verdict on a finish. With a written answer, the checker's findings on it go in as notes first.

    Motivation (tennis, 2026-12-23): the judge accepted "removing a bookmaker's margin takes 63.6 % down to 45 %", which no call
    printed. The checker re-computes the arithmetic and reads the cited claims against the evidence (runtime/claim_check.py).
    Its findings are advice for the judge and never a verdict. Called inside the evaluator's own stored step, so a replay
    returns the stored verdict and the checker is not asked again."""
    ran = "" if depth else _ledger_facts(ctx)
    if ran:
        judge_context = ran + ("\n\n" + judge_context if judge_context else "")
    if answer and claim_check.enabled():
        found = checked if checked is not None else claim_check.run(ctx, brain, key, goal, answer,
                                                                    _evidence_block(_without_own_words(judged), memo))
        block = claim_check.findings_block(found)
        if block:
            judge_context = block + ("\n\n" + judge_context if judge_context else "")
    return brain.decide(_eval_messages(goal, judged, memo, judge_context, bool(depth)), eval_schema, "eval")


REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["objections"],
    "properties": {"objections": {"type": "array", "minItems": 1, "maxItems": 3, "items": {
        "type": "object", "additionalProperties": False, "required": ["problem", "effect", "changes_decision", "settle_by"],
        "properties": {
            "problem": {"type": "string", "maxLength": 500},
            "effect": {"type": "string", "maxLength": 300, "description": "what a person acting on the answer would get wrong"},
            "changes_decision": {"type": "boolean"},
            "settle_by": {"type": "string", "maxLength": 300, "description": "the one piece of work that would settle it"}}}}}}
REVIEW_NOTE = ("The answer was good enough to accept, and a critical reader then raised the objections below. They come once and are "
               "not orders. Check each against the evidence. Where it is right, the answer changes on that point once the evidence "
               "settles it. Where it is wrong, the answer stays as it is on that point. Finish stays on offer.")


def _reader_review(ctx: Ctx, brain: Any, step: str, goal: str, history: list[dict], memo: Memo, context: str) -> str:
    """The objections that would change a decision made on the accepted answer, as text for the lead; "" when there are none.

    Motivation (coffee mission f16fc1e9, 2026-12-23): the evaluator accepted a year-ahead price range of 4 per cent either way,
    where past years moved -32 to +61 per cent. Told that in its own prompt and in the evidence it still accepted, 39 times in 40
    over two models. The same models, asked for the strongest objections, named the range every time. They object to every
    answer, though, so an objection cannot be a verdict: it is work for the lead, given once, and the evaluator still decides."""
    def ask(_c: Ctx) -> list[dict]:
        messages = _eval_messages(goal, history, memo, context)
        try:
            out = brain.decide([{"role": "system", "content": prompts.current("reviewer").text}, messages[1]], REVIEW_SCHEMA, "review")
        except Exception as exc:                 # noqa: BLE001 - a review helps; its absence must not cost an accepted answer
            log.warning("no reader review: %s", type(exc).__name__)
            return []
        found = out.get("objections") if isinstance(out, dict) else None
        return [o for o in found or [] if isinstance(o, dict)]
    return "\n".join(f"- {o.get('problem')} Effect: {o.get('effect')} To settle it: {o.get('settle_by')}"
                     for o in ctx.step(step, ask) or [] if o.get("changes_decision"))


def _repair_messages(goal: str, history: list[dict], memo: Memo, answer: str, bad: list[str],
                     context: str = "") -> list[dict]:
    system = prompts.current("evaluator").text
    user = (f"Goal:\n{goal}\n\n{context + chr(10) + chr(10) if context else ''}{_evidence_block(history, memo)}\n\n"
            f"Your draft answer:\n{answer}\n\n"
            f"{prediction_quality.setting_hint(history, bad)}"
            f"These figures in the draft do not appear in the evidence: {', '.join(bad)}. Rewrite the answer and remove "
            "each of them, row numbers included. Describe a row in words if the evidence gives no number for it. Use only "
            "figures that appear in the evidence above, and say plainly when a figure is not available. Return the "
            "verdict met with the rewritten answer.")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


FORECAST_TOOLS = ("backtest_series", "timesfm_forecast", "forecast_report", "calibrate_intervals")


def _completed_forecast_tools(ctx: Ctx | None) -> str:
    """One ledger fact: the forecast tools that completed, sub-agents included; "" when none did.

    Motivation (S&P 500 run, 2026-12-30): three backtests and a forecast pack completed in sub-agents, later sub-agents without
    those tools reported them unavailable, and the accepted answer said no backtest had run."""
    store = getattr(ctx, "store", None)
    ran = [] if store is None else [t for t in FORECAST_TOOLS if store.tool_results(ctx.mission_id, t)]
    if not ran:
        return ""
    return (f"Forecast tools that completed in this mission, sub-agents included (from the run ledger): {', '.join(ran)}. "
            "A sub-agent saying a tool is unavailable speaks of its own tool list only." + _timesfm_values(store, ctx.mission_id)
            + _pack_range(store, ctx.mission_id) + _tested_dates(store, ctx.mission_id))


TIMESFM_SHOWN = 6          # distinct TimesFM forecasts stated to the final check and the writer, newest first


def _timesfm_values(store, mission_id: str) -> str:
    """What TimesFM itself returned, from the ledger, so a cell's own numbers cannot pass as its forecast; "" when unknown.

    Motivation (AUD/USD run, 2026-12-30): a sub-agent's cell replaced TimesFM's centre with a four-month average, kept its
    range, saved the file as timesfm_forecast.json, and the answer gave 0.679 as TimesFM's forecast (it had returned 0.651)."""
    lines: dict[str, None] = {}
    unfinished: dict[str, None] = {}
    ranged = False
    for result in reversed(store.tool_results(mission_id, "timesfm_forecast")):
        if not isinstance(result, dict):
            continue
        for name, r in (result.get("series") or {"": result}).items():
            point = r.get("point") if isinstance(r, dict) else None
            if not isinstance(point, list) or not point:
                continue
            dates = r.get("point_dates") or r.get("future_dates") or []
            quantiles = r.get("quantiles") if isinstance(r.get("quantiles"), dict) else {}
            low, high = quantiles.get("0.1") or r.get("q10"), quantiles.get("0.9") or r.get("q90")
            bands = (isinstance(low, list) and isinstance(high, list) and len(low) == len(high) == len(point)
                     and all(isinstance(v, (int, float)) for v in (*low, *high)))
            ranged = ranged or bands
            def at(i: int) -> str:
                said = [str(dates[i])] if len(dates) == len(point) else []
                said += [f"range {round(low[i], 4)} to {round(high[i], 4)}"] if bands else []
                return f"{point[i]} ({', '.join(said)})" if said else f"{point[i]}"
            observed = r.get("last_observed") or {}
            last = observed.get("value")
            if observed.get("period_unfinished"):
                unfinished[(f"{name}: " if name else "") + f"the last period, labelled {observed.get('date')}, had not "
                           f"ended when the run was made: {last} is the latest so far, not a figure for the whole period"] = None
            lines[(f"{name}: " if name else "") + f"{at(0)} to {at(-1)}"
                  + (f", after a last observed {last}" if last is not None else "")] = None
    if not lines:
        return ""
    said = (" TimesFM returned: " + "; ".join(list(lines)[:TIMESFM_SHOWN]) + ". A different number is not TimesFM's forecast: "
            "it is a simple rule, a combination or a cell's own calculation, and is named as that.")
    if ranged:
        said += (" Each period has its own range, around TimesFM's median: one period's range is not the range for every "
                 "period, and it is not a range around a flat line or any other centre.")
    if unfinished:
        said += " " + "; ".join(list(unfinished)[:TIMESFM_SHOWN]) + "."
    return said


def _pack_range(store, mission_id: str) -> str:
    """What the newest forecast pack's range is not: calibrated, or tested around the line it was moved onto; "" otherwise.

    Motivation (second AUD/USD run, 2026-12-31): the answer called an uncalibrated range calibrated."""
    for result in reversed(store.tool_results(mission_id, "forecast_report")):
        forecast = result.get("forecast") if isinstance(result, dict) else None
        if not isinstance(forecast, dict):
            continue
        centre = forecast.get("centre") if isinstance(forecast.get("centre"), dict) else {}
        config = forecast.get("config") if isinstance(forecast.get("config"), dict) else {}
        band = config.get("band") if isinstance(config.get("band"), dict) else {}
        scored = isinstance(centre.get("band"), dict) and centre["band"].get("coverage_scored") is not None
        # band_source says how the drawn range was made (report_tool); the flag under it stays False after a calibration.
        source = config.get("band_source")
        if scored or source not in (None, "raw", "recentred") or band.get("calibrated") is not False:
            return ""
        said = " The range in the latest forecast pack was not calibrated: it was not adjusted to past misses."
        if source == "recentred" or (source is None and (centre.get("rule") or "timesfm") != "timesfm"):
            said += (" It is TimesFM's width moved onto another centre line, and that moved range was not tested on past "
                     "windows; a backtest's coverage figure is for TimesFM's own range.")
        return said
    return ""


def _tested_dates(store, mission_id: str) -> str:
    """The first and last dates each backtest tested, from the ledger; "" when unknown.

    Motivation (AUD/USD run, 2026-12-31): the answer said the windows ran from January 2010; the first began in 2015."""
    spans: dict[str, None] = {}
    for result in reversed(store.tool_results(mission_id, "backtest_series")):
        if not isinstance(result, dict):
            continue
        for name, r in (result.get("series") if isinstance(result.get("series"), dict) else {"": result}).items():
            rows = [w for w in (r.get("per_origin") or [] if isinstance(r, dict) else []) if isinstance(w, dict)]
            if not rows or not rows[0].get("window_start_date") or not rows[-1].get("window_end_date"):
                continue
            spans[(f"{name}: " if name else "") + f"{len(rows)} windows covering {str(rows[0]['window_start_date'])[:10]} to "
                  f"{str(rows[-1]['window_end_date'])[:10]}"] = None
    if not spans:
        return ""
    return " Backtests tested these dates (first to last), and no others: " + "; ".join(list(spans)[:TIMESFM_SHOWN]) + "."


CELL_ERRORS_SHOWN = 8     # distinct errors stated to the final check and the writer, newest cell first
CELL_ERROR_CHARS = 160
# An exception name followed by its message, the word ERROR, or "failed:". Error measures ("Standard error: 0.4") match none.
_CELL_ERROR = re.compile(r"\bERROR\b|\b\w+(?:Error|Exception)\b\s*[:(]|(?i:\bfailed\s*:)")
# A line of help() output names exception classes without any having been raised.
_HELP_LINE = re.compile(r"^(?:(?:\|\s*)?class\s+\w+\(|\|.*\b(?:inherited from|defined here)\b)")


def _cell_errors(ctx: Ctx | None) -> str:
    """The errors this mission's calculations reported, crashed cells and caught errors alike; "" when none did.

    Motivation (AUD/USD run, 2026-12-30): every significance test raised inside its cell, the cell printed the error and
    finished ok, and the answer said which signals were significant."""
    store = getattr(ctx, "store", None)
    if store is None:
        return ""
    caught: dict[str, list] = {}                      # message -> [sentence, lines that carried it]; cells that finished ok
    crashed: dict[str, list] = {}
    for result in reversed(store.tool_results(ctx.mission_id, "sandbox_python")):
        if not isinstance(result, dict):
            continue
        failed = result.get("ok") is False
        hits = [(line.strip(), m.start()) for line in str(result.get("stdout") or "").splitlines()
                if not _HELP_LINE.match(line.strip()) and (m := _CELL_ERROR.search(line.strip()))]
        if failed:
            tail = [ln.strip() for ln in str(result.get("stderr_tail") or "").splitlines() if ln.strip()]
            hits += [(tail[-1], 0)] if tail else []
        verb = "failed with" if failed else "printed"
        for line, start in hits:
            entry = (crashed if failed else caught).setdefault(
                line[start:][:CELL_ERROR_CHARS], [f"run {result.get('run_id')} {verb} \u00ab{line[:CELL_ERROR_CHARS]}\u00bb", 0])
            entry[1] += 1
    # A crash is seen by the model that ran the cell; an error caught inside a cell that finished ok is the one read past.
    found = [*caught.values(), *(v for k, v in crashed.items() if k not in caught)]
    if not found:
        return ""
    shown = [text + (f" ({n} such lines)" if n > 1 else "") for text, n in found[:CELL_ERRORS_SHOWN]]
    more = len(found) - len(shown)
    return ("Calculations that reported an error in this mission (from the run ledger; a later cell may have done them "
            "again): " + "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
            + ". A result stands only where a cell printed or saved it.")


def _ledger_facts(ctx: Ctx | None) -> str:
    """What the ledger says about the calls themselves, for the final check and the writer; "" when there is nothing."""
    return "\n\n".join(part for part in (_completed_forecast_tools(ctx), _cell_errors(ctx)) if part)


SUMS_SHOWN = 6             # wrong sums named to the writer


def _sum_facts(ctx: Ctx | None) -> str:
    """What the newest arithmetic check of an earlier draft recomputed differently, for the writer; "" when nothing.

    Motivation: panel rounds of 30 and 31 December 2026. 3 of the 7 real faults in refused answers were wrong sums, and the
    checker's findings reached the judge only. A fact with its doubt stated: the checker can pick the wrong expression."""
    latest = getattr(getattr(ctx, "store", None), "latest_step", None)
    # The lead's checks only: a sub-agent's (d1.*) are numbered higher and are about its own report.
    found = latest(ctx.mission_id, "claimcheck:d0:", "claimcheck:final:d0:") if latest is not None else None
    wrong = [str(f.get("detail") or "") for f in (found or {}).get("findings") or [] if f.get("kind") == "calculation"]
    if not wrong:
        return ""
    return ("Sums in an earlier draft that code recomputed differently (the check can be wrong: compare each with the evidence; "
            "correct the figure or leave it out, and do not mention this check):\n"
            + "\n".join(f"- {' '.join(w.split())[:400]}" for w in wrong[:SUMS_SHOWN]))


OUTSIDE_SOURCES = 8        # web sources shown to the composer
OUTSIDE_PASSAGE = 320      # characters of the best passage per source


def _outside_block(ctx: Ctx | None) -> str:
    """The web sources this mission read, as one pinned block for the composer, taken from the ledger so compaction cannot drop them
    (live: research ran, yet the answer said no outside drivers were considered). Newest research first, deduplicated by url."""
    if ctx is None:
        return ""
    seen: dict[str, str] = {}
    for res in reversed(ctx.store.tool_results(ctx.mission_id, "web_research")):
        for src in (res.get("sources") or []) if isinstance(res, dict) else []:
            url = str(src.get("final_url") or src.get("url") or "")
            if not url or url in seen:
                continue
            best = (src.get("passages") or [{}])[0].get("text", "")
            host = re.sub(r"^https?://(?:www\.)?", "", url).split("/")[0]
            seen[url] = (f"- {src.get('title', '')[:140]} | {host} | {src.get('date') or 'undated'} | tier {src.get('tier', '?')}: "
                         f"{' '.join(str(best).split())[:OUTSIDE_PASSAGE]}")
    if not seen:
        return ""
    return "Outside sources read by the research step (cite by site and date; context, never a forecast input):\n" + "\n".join(list(seen.values())[:OUTSIDE_SOURCES])


def _without_figures(reason: str) -> str:
    """A verdict's reason without its figures. Live WTI rep10 (2026-11-23): the composer copied the unsupported figures the
    reason named into the answer, and the answer failed the figure check on them."""
    reason = re.sub(r"\s*\([^()]*\d[^()]*\)", "", reason or "")
    reason = re.sub(r"[$\u00a3\u20ac]?-?\d[\d,]*(?:\.\d+)?\s?%?", "", reason)
    return re.sub(r"\s{2,}", " ", reason).strip()


def _rejected_draft(verdict: dict) -> str:
    """The composer's draft after too many refused finishes: the content, then what the last review found, to act on.

    Panel rounds of 30 and 31 December 2026: asked to write the gap under 'Not settled', the composer quoted the evaluator's
    complaint about an earlier draft in 7 of 23 answers, where it no longer described the text."""
    draft = str(verdict.get("answer") or "").strip() or (
        "(No draft was written.) Write the answer from the evidence above: every result the analysis established for the goal "
        "(data checks, backtest scores against the simple rules, the forecast and its range, files), as fully as for a finished "
        "answer.")
    found = _without_figures(str(verdict.get("reason") or ""))
    if not found:
        return draft
    return (f"{draft}\n\nA review of an earlier draft found: {found}\nCorrect the text where the evidence allows, and leave out "
            "what it does not support. Do not mention the review or quote it. End with a short section headed 'Not settled' that "
            "says in plain words what the evidence does not establish.")


# A sentence that talks about the answer itself, as a review does ("The written answer claims ...").
_COMPLAINT = re.compile(r"^[-*+\s]*(?:\*\*)?(?:not settled:?\s*)?(?:\*\*\s*)?the (?:written |delivered )?(?:answer|draft)(?:'s own text)? "
                        r"(?:(?:still|also|correctly|previously|then|instead) )*"
                        r"(?:states|claims|cites|presents|misstates|misstated|contains|reports|acknowledges|must|omits|fails|says|"
                        r"claimed|stated)\b", re.I)
_REVIEW_WORDS = 7          # consecutive words shared with the review that make such a sentence a quotation of it
_FOLLOW_ON_WORDS = 10      # ...and the longer run that takes a later sentence of the same line with it
_HEADING = re.compile(r"^\s*(?:#{1,6}\s|\*\*[^*]+\*\*:?\s*$)")


def _without_review_talk(text: str, reason: str) -> str:
    """``text`` without the sentences that quote the review of an earlier draft.

    Logic: a sentence goes only when it speaks about "the answer" the way a review does and repeats the review's words; later
    sentences of the same line that go on quoting it go with it. Table rows are never touched, and a 'Not settled' heading
    left with nothing under it goes too. Sharing the review's words alone is not enough: the review quotes the draft."""
    def words(t: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", t.lower())

    said = words(reason)

    def grams(n: int) -> set[tuple]:
        return {tuple(said[k:k + n]) for k in range(len(said) - n + 1)}

    short, long = grams(_REVIEW_WORDS), grams(_FOLLOW_ON_WORDS)

    def quotes(sentence: str, found: set, n: int) -> bool:
        w = words(sentence)
        return any(tuple(w[k:k + n]) in found for k in range(len(w) - n + 1))

    lines, cut = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("|"):
            lines.append(line)
            continue
        kept, inside = [], False
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if _COMPLAINT.match(sentence) and quotes(sentence, short, _REVIEW_WORDS):
                inside = cut = True
            elif not (inside and quotes(sentence, long, _FOLLOW_ON_WORDS)):
                kept.append(sentence)
        joined = " ".join(kept)
        if joined != line and joined.strip() in ("", "-", "*", "+"):
            continue
        lines.append(joined if inside else line)
    if not cut:
        return text

    def empty_below(at: int) -> bool:
        below = next((x for x in lines[at + 1:] if x.strip()), None)
        return below is None or bool(_HEADING.match(below))

    out = [x for k, x in enumerate(lines) if not (_HEADING.match(x) and "settled" in x.lower() and empty_below(k))]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).rstrip()


def _gap_draft(verdict: dict) -> str:
    """The composer's draft when the run stops short of "met". The evaluator's answer when it wrote one; otherwise an instruction
    to write up what the evidence establishes, with the open gap last. Live electricity rep9 (2026-11-23): the draft was the
    evaluator's reason alone, so the person got one paragraph about missing ledger entries and none of the panel backtest or the
    forecast pack the run had built."""
    answer, reason = verdict.get("answer", "") or "", verdict.get("reason", "") or ""
    if answer.strip():
        return answer
    # The gap is described without its figures. Live WTI rep10 (2026-11-23): the reason named the unsupported figures ("2.1%
    # outliers, drift MASE 7.12"), the composer copied it into 'Not settled', and the answer failed the figure check on them.
    reason = _without_figures(reason)
    return ("(No draft was written.) Write the answer from the evidence above: every result the analysis established for the "
            "goal (data checks, backtest scores against the simple rules, the forecast and its range, files), as fully as for a "
            "finished answer. End with a short section headed 'Not settled' that says, in plain words: " + (reason or "the goal is "
            "not fully met."))


def _scan_break_dates(history: list[dict]) -> list[str]:
    """The level-shift dates of the newest saved data scan (YYYY-MM-DD), in order; empty when none is saved or readable."""
    try:
        findings = contracts._saved_scan_findings(history, SANDBOX_ROOT) or []
    except Exception:                                    # noqa: BLE001 - the composer writes without it
        return []
    out = [str(b.get("at", ""))[:10] for f in findings if f.get("id") == "changepoints.level_shift"
           for b in ((f.get("evidence") or {}).get("breaks") or []) if isinstance(b, dict) and b.get("at")]
    return sorted(dict.fromkeys(out))


def _compose_messages(goal: str, history: list[dict], memo: Memo, context: str, draft: str,
                      bad: list[str] | None = None, ctx: Ctx | None = None, fixes: str | None = None) -> list[dict]:
    system = prompts.current("composer").text
    outside = _outside_block(ctx)
    ran = "\n\n".join(part for part in (_ledger_facts(ctx), _sum_facts(ctx)) if part)
    if ran:
        outside = ran + ("\n\n" + outside if outside else "")
    trust = contracts.trust_statement(history)
    if trust:
        outside = ("Accuracy facts (computed; an accuracy paragraph with exactly these figures is appended after your answer, so "
                   "do not restate coverage or MASE figures that differ from it, and never call the forecast better than a simple rule "
                   "unless these facts say so. When they give the total's 80% range, that is the range to quote; any other "
                   "bound is named for what it assumes. When they say the measure is a level, give no total over days or "
                   "series, only averages and each day's or series' own values):\n" + trust + ("\n\n" + outside if outside else ""))
    from prophet_agent.runtime import league_table
    if league_table.table_markdown(history):
        outside = ("Two tables are appended after your answer by code: the observed table of the played results (played, "
                   "won, drawn, lost, goals, goal difference, points) and a table of every team from the newest season "
                   "simulation (points now, expected final points, 10-90 range, expected position and probabilities). Do "
                   "not write your own table of standings, expected points or probabilities; name the leading teams and "
                   "their figures only as those tables give them, and refer to them for the rest."
                   + ("\n\n" + outside if outside else ""))
    breaks = _scan_break_dates(history)
    if breaks:
        # Rounds 20261211-162152 and 20261212-013330 (AURATE): "a level shift in 2020" and "a regime change in 2020 were detected by
        # the scan", where the saved scan's breaks were 1992, 2008, 2013 and 2023. The check refused both; the rewrite kept 2020.
        outside = (f"The saved data scan found level shifts at exactly these dates: {', '.join(breaks)}. When you say what the "
                   "scan found, name only these dates. A change at any other date (a crisis, a policy move) was not found by the "
                   "scan: do not attribute it to the scan or call it a detected shift or regime change."
                   + ("\n\n" + outside if outside else ""))
    from prophet_agent.runtime import scan_table as _st
    if _st.table_markdown(history):
        outside = ("A driver-scan block (every outside driver tested, its measured gain and decision) is appended after your "
                   "answer by code. Do not retype its figures or say those drivers were not retrieved; say in a sentence that "
                   "the scan was run and what it found." + ("\n\n" + outside if outside else ""))
    from prophet_agent.runtime import market_block as _mb
    if _mb.table_markdown(history):
        outside = ("A block of event-market prices (traded contracts for the decision, the recession, the season's winner; each "
                   "with its volume and address) is appended after your answer by code. Write no market price, probability or "
                   "percentage of your own: the block carries them (round 20261130-221938: a typed '20 to 25 per cent' "
                   "recession price stood above the block's 2.8). Say in a sentence, in words, whether the markets' view "
                   "agrees with the forecast, and say so only when the market's path and the forecast's centre move the same way "
                   "over the same months; when they point different ways, say the markets disagree and name both directions "
                   "(round 20261206-194609, AURATE: 'markets agree, both price cuts from early 2027' under a centre that rose "
                   "from 4.87 to 5.41)." + ("\n\n" + outside if outside else ""))
    from prophet_agent.runtime import monthly_path
    if monthly_path.derived_markdown(history, goal):
        outside = ("A monthly table derived from the quarterly forecast is appended after your answer by code (each month "
                   "carries its quarter's median and 10-90 range). Say that the published grain is quarterly, that no "
                   "monthly figure is published, and that the monthly values are the quarter's forecast held for each "
                   "month; do not write your own monthly figures." + ("\n\n" + outside if outside else ""))
    user = (f"Goal:\n{goal}\n\n{context + chr(10) + chr(10) if context else ''}{_pack_pin(history, goal)}"
            f"{_evidence_block(history, memo)}"
            f"\n\n{outside + chr(10) + chr(10) if outside else ''}Draft (the content to keep; its formatting was lost):\n{draft}"
            + _asked_block(goal, "composer"))
    if bad:
        user += (f"\n\nThese figures in the draft do not appear in the evidence: {', '.join(bad)}. Remove each of them, "
                 "row numbers included. Describe a row in words if the evidence gives no number for it.")
    if fixes:
        user += (f"\n\nThese statements in the draft disagree with the stored analysis output: {fixes}. Rewrite each one to say "
                 "what the output says, or take it out. Keep everything else.")
    user = _agents_by_name(user, history)
    return [{"role": "system", "content": system}, {"role": "user", "content": user + "\n\nWrite the final answer in Markdown."}]


def _agents_by_name(text: str, history: list[dict]) -> str:
    """``text`` with this mission's sub-agent ids replaced by what each was asked about.

    Coffee mission f16fc1e9 (2026-12-23): the answer cited "a5" and "a12" as sources, 14 to 25 times in ten rewrites, whatever the
    writer was told. An id it never sees is one it cannot cite."""
    names: dict[str, str] = {}
    for h in history:
        if h.get("kind") == "subagent" and h.get("agent_id"):
            names[str(h["agent_id"])] = grounding.agent_label(h)
    if not names:
        return text
    ids = "|".join(sorted(map(re.escape, names), key=len, reverse=True))
    return re.sub(rf"(?<![\w./-])(?:(?:sub-agent|agent|lane)s? )?({ids})(?![\w/-])", lambda m: f'our research on "{names[m.group(1)]}"', text)


# A sub-agent (depth 1) cannot start lanes or delegate: those plans were refused every time and planned again. Live round
# 20261128-063203: 924 "lanes" decisions in VNUNEMP, 126 of 166 in AUUNEMP, 14 in a row in SPX and in EPL lane a5. The
# nested planner is not offered them, nor the fields that only describe work handed on: while they were offered (comparison run,
# 2026-12-22) researchers finished with their own brief copied into tasks and lanes, their report cut off in the rationale and
# the conclusion blank, in 9 of 14 finishes.
_HANDS_ON = {"task", "tasks", "lanes", "agent_type", "tools", "deliverable", "constraints", "resume", *a2a.BRIEF_FIELDS}
PLAN_SCHEMA_NESTED: dict[str, Any] = {
    **PLAN_SCHEMA,
    "properties": {**{k: v for k, v in PLAN_SCHEMA["properties"].items() if k not in _HANDS_ON},
                   "action": {"type": "string", "enum": ["call_tool", "ask_user", "finish"]}},
    **({"allOf": [c for c in PLAN_SCHEMA["allOf"] if c.get("if", {}).get("properties", {}).get("action", {}).get("const")
                  not in ("lanes", "delegate")]} if "allOf" in PLAN_SCHEMA else {}),
}


# Round 20261128-222642 (EPL): after the evaluator met the forecast, a check asked for the driver map and the lead sent 50
# "lanes" plans in 413 minutes, most refused as already run. A refused plan is not a tool call, so the stall rule never saw
# it. After LANES_REFUSED_LIMIT refused lane plans in a row, or LANES_REFUSED_TOTAL in all, the lead is told so. Lanes stay
# on offer (owner, 2026-12-28), except for the one decision that follows that many in a row (owner, 2026-12-31: a lead asked
# for finished researchers 40 times running and never made the forecast).
LANES_REFUSED_LIMIT = 3
LANES_REFUSED_TOTAL = 6
LANES_EXHAUSTED_NOTE = ("Lane plans were refused again and again: every brief already ran or the mission's lane allowance is "
                        "spent. Use what the lanes reported (a family searched with nothing found is recorded as searched, "
                        "not found). A new lane brief is still allowed if it asks a different question.")


def lanes_exhausted(history: list[dict]) -> bool:
    refused = [h for h in history if isinstance(h, dict) and h.get("kind") == "lanes"]
    flags = [bool(h.get("error")) for h in refused]
    run = 0
    for f in reversed(flags):
        if not f:
            break
        run += 1
    return run >= LANES_REFUSED_LIMIT or sum(flags) >= LANES_REFUSED_TOTAL


LANES_PAUSED_NOTE = (f"Researchers are not offered for this one step: the last {LANES_REFUSED_LIMIT} requests for them were refused. "
                     "Their reports are already in the evidence. They are offered again after this step.")


def lanes_paused(history: list[dict]) -> bool:
    """Whether the newest LANES_REFUSED_LIMIT things done were all refused requests for researchers."""
    last = history[-LANES_REFUSED_LIMIT:]
    return len(last) == LANES_REFUSED_LIMIT and all(
        isinstance(h, dict) and h.get("kind") in ("lanes", "delegate") and h.get("error") for h in last)


# Comparison run of 2026-12-23: leads sent researchers out 7 to 34 times before writing a word, EVSHARE with the same brief ten times
# and the remark that it had failed five. Nothing had told them which gap mattered, because nothing had been judged. So this many
# rounds lead to a draft, the judge says what it lacks, and researchers can go out again for that. What to ask, whom to send
# and what the draft says stay the lead's.
ROUNDS_TO_DRAFT = 5
ROUNDS_AFTER_DRAFT = 2


def _rounds_note(rounds: int, draft_due: bool) -> str:
    """How often researchers have been out since the last draft; when it is time to write, what that asks of the lead."""
    if not draft_due:
        return (f"Researchers have been out {rounds} time{'s' if rounds > 1 else ''} since the last draft. Another round is worth it only "
                "for a question whose answer would change yours and that has not been searched already.")
    return (f"Researchers have been out {rounds} times since the last draft. A draft of what their reports established is one option now. "
            "You can still look something up, run code or make the forecast yourself first. A finish with your best "
            "answer stays on offer: a range as wide as thin evidence deserves, and what is missing. Write from the evidence, not from memory: what "
            "the research did not find is a gap to name, not a blank to fill. It will be judged, and researchers can go "
            "out again for what the judge finds missing.")


PLAN_DOC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"plan": {"type": "string", "maxLength": 1500}},
    "required": ["plan"],
    "additionalProperties": False,
}
PLAN_APPROVE_WORDS = {"", "approve", "approved", "yes", "start", "go", "go ahead"}


def _answer_text(answers: dict) -> str:
    """The text the person gave, whichever option or free text they used: every string in the answers, joined."""
    parts: list[str] = []
    for value in (answers or {}).values():
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(str(v) for v in value if isinstance(v, str))
    return " ".join(p.strip() for p in parts if p.strip())


def _approved_plan_context(ctx: Ctx, brain: Any, goal: str, tools: dict[str, Tool], context: str) -> str:
    """Plan first: one planning call writes the plan, the person approves it or types a change, and the answer goes into the
    context the run reads. Both steps are stored, so a resumed part reads the same plan and answer and asks nothing again."""
    plan = ctx.step("plan:first", lambda c: brain.decide(
        [{"role": "system", "content": PLAN_FIRST_INSTRUCTION},
         {"role": "user", "content": f"Goal:\n{goal}\n\nTools that may be used: {', '.join(sorted(tools))}"}],
        PLAN_DOC_SCHEMA, "plan_first"))
    text = str(plan.get("plan") or "").strip()[:1500] or "(the planner gave no plan)"
    answers = ctx.step("plan:approve", lambda c: c.ask({"questions": [{
        "question": f"Plan for this forecast:\n\n{text}\n\nApprove it, or type what to change.",
        "header": "Plan",
        "multiSelect": False,
        "options": [{"label": "Approve", "description": "Start the forecast as planned."},
                    {"label": "Change it", "description": "Type the change in Other."}],
    }]}))
    change = _answer_text(answers)
    if change.lower() in PLAN_APPROVE_WORDS:
        return context + f"\n\nApproved plan (the person approved it as written):\n{text}"
    return context + (f"\n\nApproved plan, with the person's change. Plan written first:\n{text}\n\n"
                      f"The person changed the plan: {change}")


PLAN_FIRST_INSTRUCTION = (
    "Write the plan for this forecast in at most six short lines: the figures it will produce, the data it will use, the "
    "tools it expects to call, and what would make it stop early. Do not run anything and do not claim any result.")


def _decide_plan(brain: Any, goal: str, tools: dict[str, Tool], history: list[dict], memo: Memo, context: str,
                 note: str, *, finish_now: bool, out_of_calls: bool, nested: bool = False) -> dict:
    """The planner's decision for one step, made inside a stored step. Forced finishes never reach a tool: when the
    person asked for the answer now, or the tool allowance is spent, the decision is a finish."""
    if finish_now:
        return {"action": "finish", "rationale": "the person asked for the answer so far"}
    if out_of_calls:
        # No tool call is left, so planning another would only end the run with nothing to show.
        return {"action": "finish", "rationale": "tool budget used"}
    if _finish_refused_now(history) and (not nested or _named_step(history)):
        # The refusal stays in the evidence and in this note. Finish stays on offer: withholding it decided the next step
        # for the model (owner, 2026-12-28). A repeated identical finish is still a stall.
        note = (note + " " if note else "") + FINISH_REFUSED_NOTE
    paused = not nested and lanes_paused(history)
    if paused:
        note = (note + " " if note else "") + LANES_PAUSED_NOTE
    return brain.decide(_plan_messages(goal, tools, history, memo, context, note),
                        PLAN_SCHEMA_NESTED if nested or paused else PLAN_SCHEMA, "plan")


FINISH_REFUSED_NOTE = ("Your last finish was refused and the reason is in the evidence above. Finish stays on offer if the "
                       "answer already holds the repair.")
FORCED_AFTER_REFUSAL = 2


def _finish_refused_now(history: list[dict]) -> bool:
    """The newest evidence is a refused finish and fewer than FORCED_AFTER_REFUSAL refusals came before it."""
    last = history[-1] if history else None
    if not (isinstance(last, dict) and last.get("kind") == "evaluation" and last.get("verdict") == "not_met"):
        return False
    if last.get("review"):
        return True         # the reader's objections come once and are answered with work, however many refusals came before
    refused = sum(1 for h in history if isinstance(h, dict) and h.get("kind") == "evaluation" and h.get("verdict") == "not_met")
    return refused <= FORCED_AFTER_REFUSAL


OPEN_POINT_NOTE = ("The answer has been judged. What was said then is the open point; a saved file "
                   "or a rerun that does not bear on it changes nothing:")


def _open_point(history: list[dict]) -> str:
    """What the newest judgement of a finish asked for, "" before any finish was judged.

    Motivation (coffee mission f16fc1e9 replayed, 2026-12-23): a reader objected to the price range, and beneath the objection the
    lead read "the next unfinished checklist item must be done now: save a numeric series". In five of seven copies it saved the
    old forecast to a file, or a helper was started to do so, and finished again with the same range. Logic: the checklist helps
    while nothing has been judged; from then on the judgement is about this answer and the checklist is about forecasts at large."""
    return next((str(h.get("missing") or "") for h in reversed(history) if isinstance(h, dict) and h.get("kind") == "evaluation"
                 and h.get("verdict") == "not_met"), "")


def _named_step(history: list[dict]) -> bool:
    """Whether the newest refusal named a call this agent has not made yet."""
    last = history[-1] if history else None
    return isinstance(last, dict) and bool(last.get("untried_step"))


def _without_finish(schema: dict) -> dict:
    import copy
    out = copy.deepcopy(schema)
    out["properties"]["action"]["enum"] = [a for a in out["properties"]["action"]["enum"] if a != "finish"]
    # A rule about finishing would still offer it to a local model, whose schema has one branch for each rule.
    out["allOf"] = [c for c in out.get("allOf", []) if c["if"]["properties"]["action"].get("const") != "finish"]
    return out


def _compact_messages(goal: str, previous: str, chunk: list[dict]) -> list[dict]:
    system = prompts.current("compactor").text
    lines = _evidence_lines(chunk, start=1)
    user = (f"Goal:\n{goal}\n\nMemory so far:\n{previous or '(nothing yet)'}\n\n"
            f"New observations to fold in (oldest first):\n{lines}\n\nWrite the updated memory.")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


STUB_CHARS = 240   # one folded observation, in the memo


def _short(value: Any) -> str:
    text = value if isinstance(value, str) else canonical(value)
    return text[:60] + ("..." if len(text) > 60 else "")


def _stub(obs: dict, n: int) -> str:
    """One observation folded into the memo with no model call (round 3, A5-03). It keeps what the planner relies on: the call,
    its key result fields and its step, so read_observation can page the full result back. A pure function of the observation."""
    if obs.get("kind") == "subagent":
        return (f"{n}. sub-agent {obs.get('agent_id')} ({obs.get('agent_type')}) {obs.get('status')}: "
                f"{str(obs.get('answer', ''))[:STUB_CHARS]}")
    if obs.get("kind") == "tool":
        step = obs.get("step", n)
        args = canonical(obs.get("args"))[:120]
        if "error" in obs:
            body = "error: " + str(obs["error"])[:160]
        else:
            res = obs.get("result")
            body = "; ".join(f"{k}={_short(v)}" for k, v in list(res.items())[:6]) if isinstance(res, dict) else _short(res)
        return f"{n}. {obs.get('tool')}({args}) -> {body} [step {step}: read_observation pages the full result]"
    return f"{n}. {obs.get('kind')}: {canonical(_view(obs))[:STUB_CHARS]}"


ROLLUP_CHARS = 600
_STUB_LINE = re.compile(r"^(\d+)\. (?:sub-agent (a\d+)|([A-Za-z_]+)\()", re.M)


def _rollup(cut: str) -> str:
    """One line for the part of the memory cut to fit: which observations it held, by tool, so the planner still knows they
    exist and can page any back. Owner, 2026-11-27: the cut said only "[middle of the memory cut to fit]", and the steps in it
    were lost from the planner's sight."""
    found = _STUB_LINE.findall(cut)
    if not found:
        return "[part of the memory was cut to fit; the full record is kept, read_observation pages any step]"
    steps = [int(n) for n, _, _ in found]
    counts: dict[str, int] = {}
    for _, agent, tool in found:
        name = f"sub-agent {agent}" if agent else tool
        counts[name] = counts.get(name, 0) + 1
    tools = ", ".join(f"{k} x{v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))
    return (f"[observations {min(steps)} to {max(steps)} were folded out of this memory to fit ({tools}); their results are "
            "kept, and read_observation with the step pages any of them]")[:ROLLUP_CHARS]


def _compact(ctx: Ctx, brain: Any, goal: str, history: list[dict], memo: Memo, tag: str, *,
             view_chars: int = VIEW_CHARS, keep_recent: int = KEEP_RECENT,
             memory_chars: int = MEMORY_CHARS, boundary: bool = False) -> None:
    """Folds the observations older than the newest KEEP_RECENT into the memo once they outgrow the view. Round 3, A5-03: between
    parts this is deterministic (stubs, no model call); the model writes the memo only at a part boundary. Durable: the memo
    text comes from a stored step at a boundary, and from the stored history otherwise, so a resumed run reads the same memo."""
    pending = history[memo.covered:]
    cut = len(history) - keep_recent
    total = sum(len(_clip(_view(o))) for o in pending)
    if cut <= memo.covered or total <= view_chars:
        return
    # Fold in batches. With large cells every step is over the limit, and folding one observation per step doubles the
    # model calls (live: a compaction after every plan). A single older observation waits unless the view is far over.
    if cut - memo.covered < MIN_FOLD and total <= HARD_VIEW_FACTOR * view_chars:
        return
    chunk = history[memo.covered:cut]
    if not boundary:
        stubs = "\n".join(_stub(o, memo.covered + k + 1) for k, o in enumerate(chunk))
        text = (memo.text + "\n" if memo.text else "") + stubs
    elif (write := getattr(brain, "write", None)) is None:
        text = (memo.text + f"\n[{len(chunk)} earlier observations were left out of this view; the full record is kept.]")
    else:
        text = ctx.step(f"compact:{tag}:{cut}", lambda c: write(_compact_messages(goal, memo.text, chunk)))
    text = str(text or "").strip()
    if len(text) > memory_chars:
        # The head holds the person's asks, copied unchanged from one memory to the next: it is what a cut must not lose.
        keep_head = min(ASKS_KEEP_CHARS, memory_chars // 3)
        tail = text[-(memory_chars - keep_head - ROLLUP_CHARS):]
        text = text[:keep_head] + "\n" + _rollup(text[keep_head:len(text) - len(tail)]) + "\n" + tail
    memo.text = text
    memo.covered = cut


def _usable_questions(verdict: dict, goal: str = "") -> list[dict] | None:
    """The evaluator's questions, if it asked any and they pass the same validator as the planner's (shape, and no option that
    offers invented data in place of the real series)."""
    qs = verdict.get("questions")
    if not qs or validate_for_goal({"questions": qs}, goal):
        return None
    return qs


def _missing_figures_text(bad: list[str]) -> str:
    return (f"The draft answer states figures that no tool output printed, or that the research cited beside them does not hold: "
            f"{', '.join(bad)}. Compute them with a tool and print the exact numbers, name the source that does hold them, or remove them. Do not restate them without a source. A probability or weight that "
            "is your own judgement is stated in words with its reason, or computed from base rates you found. A range that is your own "
            "judgement goes in `estimates` when you finish, and may then be stated.")


def _compose(ctx: Ctx, brain: Any, step: str, goal: str, history: list[dict], memo: Memo, context: str, draft: str,
             bad: list[str] | None = None, fixes: str | None = None) -> str | None:
    """The finished answer as plain text. A schema-bound reply cannot carry line breaks (the decoder drops them), so the
    verdict's answer is only a draft; the text the person reads is written in a free-text call. None: the brain cannot."""
    write = getattr(brain, "write", None)
    if write is None or not draft.strip():
        return None
    reveal = getattr(brain, "reveal", None)

    def run(_c: Ctx) -> str:
        # Built inside the step, so a replay returns the stored answer and does not call the model again.
        messages = _compose_messages(goal, history, memo, context, draft, bad, ctx, fixes)
        # Only the lead's answer is shown as it arrives. A sub-agent's write and the memo compaction stay buffered.
        if reveal is None or ctx.lane != "lead":
            return write(messages)
        with reveal():
            return write(messages)

    return ctx.step(step, run)


def _conclusion(plan: dict) -> str:
    """What the agent concluded when it finished: its own words, a draft for the writer and never evidence for a figure."""
    return str(plan.get("conclusion") or "").strip() if plan.get("action") == "finish" else ""


_CLIP_MARK = re.compile(r"\.\.\.\[read_observation with step \d+ pages the rest\]")
_EVIDENCE_DUMP = re.compile(r"\n*Evidence so far \(oldest first\):[\s\S]*\Z")
_SENTENCE_END = re.compile(r"""[.!?]["')\]]*\s*$""")


def _drop_incomplete_tail(text: str) -> str:
    """Drop a trailing fragment that a clip left without a sentence end."""
    stripped = text.rstrip()
    if not stripped or _SENTENCE_END.search(stripped):
        return text
    cut = max(stripped.rfind(". "), stripped.rfind("! "), stripped.rfind("? "),
              stripped.rfind(".\n"), stripped.rfind("!\n"), stripped.rfind("?\n"))
    if cut < 0:
        return text
    return stripped[: cut + 1]


def strip_planner_notes(answer: str) -> str:
    """The answer without planner working notes.

    Live GPR 4f08ce3b (2026-12-28): the written answer copied the planner's evidence dump and a clipped
    read_observation marker. Those notes are for the planner, not the reader. After the clip is removed,
    a sentence that the clip cut mid-word is dropped."""
    if not answer:
        return answer
    clipped = bool(_CLIP_MARK.search(answer))
    text = _CLIP_MARK.sub("", answer)
    text = _EVIDENCE_DUMP.sub("", text)
    if clipped:
        text = _drop_incomplete_tail(text)
    return text.rstrip() + ("\n" if answer.endswith("\n") else "")


FORECAST_OWED = ("Not finished yet: the question asks what will happen, and there is neither a stored forecast nor a range of your own. "
                 "A history gives the range a basis; with none, the range is your estimates: low, central and high, as wide as the "
                 "evidence is thin, each with its basis.")


def _forecast_owed(plan: dict, finish: dict, history: list[dict]) -> bool:
    """A forecast was asked for and nothing holds one. Said once: a lead that still declines is left to the judge.

    DENGUE (2026-12-23): the lead had this year's cases and finished with no forecast, and the judge accepted that 8 times out of 8."""
    if plan.get("question_type") != "forecast" or finish.get("estimates") or any(h.get("kind") == "forecast_owed" for h in history):
        return False
    return not any(isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") in OUTLOOK_TOOLS and "result" in h and not h.get("error")
                   for h in contracts.with_delegated(history))


def _estimates(plan: dict, history: list[dict] = ()) -> list[dict]:
    """The lead's own judged ranges from a finish: complete, finite and in order, or left out.

    One that stands on the stored forecast's own centre is left out as well: it is that forecast, and its range is stored. RETAIL
    (2026-12-23) gave the model's line as an estimate with a wider range of its own, and the answer called that the 80% interval."""
    centres = [r["point"] for r in prediction_quality.delivered_rows(contracts.with_pack(list(history))) or []]
    out = []
    for e in (plan.get("estimates") or []) if plan.get("action") == "finish" else []:
        ends = [e.get(k) for k in ("low", "central", "high")] if isinstance(e, dict) else [None]
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in ends) and ends == sorted(ends):
            if not any(abs(e["central"] - c) <= 0.001 * abs(c) for c in centres):
                out.append(e)
    return out


def _prewrite(ctx: Ctx, brain: Any, tag: str, i: int, goal: str, history: list[dict], memo: Memo, context: str, draft: str,
              today: str | None) -> str | None:
    """The answer written before the evaluator judges a finish.

    Round 20261211-180115 (AURATE e699818c): five pre-written answers in a row held "Energy index 112.3, Metals 118.5", which no
    call printed, once with the two swapped. The evaluator refused each, the planner finished again, and each pre-write started
    from the same draft knowing nothing of the refusal, so the mission stalled partial. A pre-written answer whose figures no call
    printed is rewritten once, told which figures to remove, before it is judged."""
    prewritten = _compose(ctx, brain, f"precompose:{tag}:{i}", goal, history, memo, context, draft)
    return _without_unverified(ctx, brain, f"precomposefix:{tag}:{i}", goal, history, memo, context, prewritten, today)


def _untraced(ctx: Ctx, text: str, history: list[dict], goal: str, today: str | None) -> list[str]:
    """Figures no evidence holds and, in the lead's answer, figures the research cited beside them does not hold."""
    bad = unverified(text, history, goal, today)
    if getattr(ctx, "cited_figures", False):
        bad += [t for t in grounding.miscited(text, history, goal, today) if t not in bad]
    return bad


def _without_unverified(ctx: Ctx, brain: Any, step: str, goal: str, history: list[dict], memo: Memo, context: str,
                        text: str | None, today: str | None) -> str | None:
    """``text`` rewritten once without the figures no call printed, told which they are; ``text`` itself when none or the
    rewrite comes back empty.

    Round 20261211-222220 (GOLD ddd83c1e): the pre-written answers had "106.2" and "694" taken out, then the write-up after the
    refused finishes was composed afresh from the evaluator's draft and put both back."""
    bad = _untraced(ctx, text, history, goal, today) if text and text.strip() else []
    if bad:
        fixed = _compose(ctx, brain, step, goal, history, memo, context, text, bad=bad)
        if fixed and fixed.strip():
            return fixed
    return text


VOLATILE_KEYS = ("run_id", "outputs", "manifest", "files")   # differ on every run of the same call, so a repeat is still a repeat


def _signature(obs: dict) -> str:
    if "sig" in obs:                 # a pointer carries the signature of the call it points to, so stall detection sees it
        return obs["sig"]
    res = obs.get("result")
    if isinstance(res, dict):
        res = {k: v for k, v in res.items() if k not in VOLATILE_KEYS}
    args = obs.get("args")
    if obs.get("tool") == "sandbox_python" and isinstance(args, dict):
        # The carry list names the run ids of earlier cells, and those change on every run. Live Beijing 3581d07d (2026-11-23):
        # the same ledger cell ran 57 times with new carry ids each time, so no window of identical calls was ever seen.
        # Round 6m: the code is compared as Python reads it, and a run folder in the output (a traceback names one) is not an
        # outcome. Before, an identical failure in another folder looked like progress, and the stall rule never fired.
        args = {k: (_code_form(v) if k == "code" and isinstance(v, str) else v)
                for k, v in args.items() if k not in ("carry", "name")}      # a new name on the same code is a repeat
        sig = canonical({"tool": obs.get("tool"), "args": args, "result": res, "error": obs.get("error")})
        return RUN_FOLDER.sub("<run>", sig)
    return canonical({"tool": obs.get("tool"), "args": args, "result": res, "error": obs.get("error")})


def _error_run(history: list[dict]) -> int:
    """How many of the newest tool calls in a row failed with the same error signature."""
    first, n = None, 0
    for h in reversed(history):
        if h.get("kind") != "tool":
            continue
        sig = _error_signature(h)
        if not sig or (first is not None and sig != first):
            break
        first, n = sig, n + 1
    return n


RECUR_WINDOW = 10   # recent calls of one tool in which a recurring failure is counted


def _error_recurrence(history: list[dict], window: int = RECUR_WINDOW) -> int:
    """How often the newest failure's signature appears among the last ``window`` calls of the same tool, whatever ran in
    between. Live (WTI): one broken line was resent 8 times between other calls, so a count of failures strictly in a row
    never reached the hand-over threshold."""
    calls = [h for h in history if h.get("kind") == "tool"]
    if not calls or not (sig := _error_signature(calls[-1])):
        return 0
    same = [h for h in calls if h.get("tool") == calls[-1].get("tool")][-window:]
    return sum(_error_signature(h) == sig for h in same)


def _runs_with_outputs(history: list[dict]) -> list[tuple[str, set[str]]]:
    """(run id, output paths) of every analysis or report step in this mission, oldest first."""
    runs: list[tuple[str, set[str]]] = []
    seen: set[str] = set()
    for h in _with_subagent_steps(history):
        res = h.get("result") if h.get("kind") == "tool" else None
        if not isinstance(res, dict) or not isinstance(res.get("run_id"), str):
            continue
        paths: set[str] = set()
        for o in res.get("outputs") or res.get("files") or []:
            if isinstance(o, str):
                paths.add(o.split(" (")[0])
            elif isinstance(o, dict) and isinstance(o.get("path"), str):
                paths.add(o["path"])
        if res["run_id"] in seen:
            continue
        seen.add(res["run_id"])
        runs.append((res["run_id"], paths))
    return runs


def _with_subagent_steps(history: list[dict]) -> list[dict]:
    """The history with each sub-agent's own steps in place of its report. VN Unemployment (2026-11-27): a file an analyst
    wrote was not auto-mounted for the lead, which then opened in/carried/<that file> and failed."""
    out: list[dict] = []
    for h in history:
        if h.get("kind") == "subagent" and isinstance(h.get("evidence"), list):
            out.extend(e for e in h["evidence"] if isinstance(e, dict))
        out.append(h)
    return out


AUTO_CARRY_KINDS = (".json", ".csv", ".parquet", ".txt")
from prophet_agent.tools.sandbox_tool import MAX_CARRY as AUTO_CARRY_MAX   # never more than the tool accepts


def _carry_by_name(args: Any, history: list[dict], earlier: Sequence = ()) -> Any:
    """A carried output named with a wrong run id, found by its file name among this mission's runs.

    Panel rounds since 27 December refused 168 cells in 29 missions: the model typed a sub-agent's id ("a134") or mistyped the
    32-character run id. One earlier run wrote the file: use it (the cell says so). Two or more: the tool refuses and lists
    them. Only "out/..." names are looked up, and a run that holds the file on disk is left as given. (Owner, 2 January 2027.)"""
    if not isinstance(args, dict) or not isinstance(args.get("carry"), list):
        return args
    wrote: dict[str, set[str]] = {}
    for run, paths in [*earlier, *_runs_with_outputs(history)]:
        wrote.setdefault(run, set()).update(paths)

    def found(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        run, rel = str(item.get("run_id", "")), str(item.get("file", ""))
        if not rel.startswith(f"{OUT_DIR}/") or rel in wrote.get(run, ()) \
                or (RUN_ID_RE.match(run) and (SANDBOX_ROOT / run / rel).is_file()):
            return item
        makers = [r for r, paths in wrote.items() if rel in paths]
        if len(makers) == 1:
            return {"run_id": makers[0], "file": rel, "was_run_id": run}
        return {**item, "written_by": makers} if makers else item

    carry = [found(item) for item in args["carry"]]
    return args if carry == args["carry"] else {**args, "carry": carry}


def _auto_carry(args: Any, history: list[dict], earlier: Sequence = ()) -> Any:
    """Every sandbox run starts with an empty out/. The newest earlier output of each data file (json, csv, parquet, txt) is
    mounted at in/carried/<file name> automatically, beside whatever the planner carried itself: live missions kept opening
    out/scan.json or in/carried/scan.json without carrying it (about 15 failed cells in one run). Deterministic from the
    history, so a replay asks for the same call."""
    if not isinstance(args, dict):
        return args
    newest: dict[str, tuple[str, str]] = {}
    # Panel round 20270101-123606 (EPL): files earlier sub-agents wrote were in no sub-agent's history, so none was mounted.
    for run, paths in [*earlier, *_runs_with_outputs(history)]:
        for p in sorted(paths):
            if p.lower().endswith(AUTO_CARRY_KINDS):
                name = p.rsplit("/", 1)[-1]
                newest.pop(name, None)          # kept in the order last written, for the limit below
                newest[name] = (run, p)
    given = [c for c in args.get("carry") or [] if isinstance(c, dict)]
    # Panel round 5 (NGSTORAGE): three cells each carried a different earlier ledger, so every save held only some of the
    # stages and the checklist never saw four. A carried ledger is always the newest one of that name in the mission.
    given = [({**c, "run_id": newest[name][0], "file": newest[name][1]}
              if (name := str(c.get("file", "")).rsplit("/", 1)[-1]) in newest
              and contracts.LEDGER_FILE.fullmatch(f"out/{name}") else c) for c in given]
    have = {str(c.get("file", "")).rsplit("/", 1)[-1] for c in given}
    room = max(0, AUTO_CARRY_MAX - len(given))
    wanted = [name for name in newest if name not in have]
    if len(wanted) > room:
        code = str(args.get("code") or "")
        wanted = sorted(reversed(wanted), key=lambda name: name not in code)[:room]      # named ones, then the newest
    extra = [{"run_id": newest[name][0], "file": newest[name][1]} for name in sorted(wanted)]
    if not extra:
        return args
    return {**args, "carry": given + extra}


TABLE_TEXT_TOOLS = ("validate_table", "bind_series")


def _typed_table_refusal(name: str, args: Any, history: list[dict], goal: str) -> str | None:
    """Why a table passed as CSV text is refused: its rows name members, or carry figures, that no fetched data holds.

    Motivation: panel round 10 (EPL). The planner typed a 22-row standings table into validate_table: clubs from memory
    (Leicester, Southampton, Wolves, West Ham) that no downloaded file names, with points no tool computed. A table check that
    accepts a typed table checks the model's memory, not the data. The grounding check caught the figures only at the end.
    Logic: the first cell of each data row must appear in the request or in what the tools returned (case and spacing
    ignored), and the figures in the text must pass the same grounding check as an answer. None when the call is not a
    table tool with csv text, or when the table traces to the evidence. Decided from stored history: a replay refuses alike.
    """
    if name not in TABLE_TEXT_TOOLS or not isinstance(args, dict) or not isinstance(args.get("csv"), str):
        return None
    lines = [ln for ln in args["csv"].splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    seen = grounding._norm_name(grounding.evidence_text(history, goal))
    names = [ln.split(",")[0].strip().strip('"') for ln in lines[1:]]
    unsourced = [n for n in names if n and not re.fullmatch(r"[\d.,%+-]+", n) and grounding._norm_name(n) not in seen]
    figures = unverified(args["csv"], history, goal)
    if not unsourced and not figures:
        return None
    what = (f"rows name {', '.join(unsourced[:5])}, which no fetched data names" if unsourced
            else f"figures {', '.join(figures[:5])} appear in no tool output")
    return (f"the csv table was not checked: {what}. A table comes from fetched data: build it in a sandbox run from the "
            "downloaded file and pass its dataset_id or the run's output, not text typed from memory")


def _drop_unsourced_entities(args: Any, history: list[dict], goal: str) -> tuple[Any, list[str]]:
    """A list of expected members (clubs, constituents) that the request and the fetched data do not name is left out.

    Motivation: panel round 9 (EPL). Before any download, the planner stated a table claim whose expected_entities were
    last season's clubs from memory (Burnley, Leicester City, Southampton, West Ham United). Two independent sources then
    named this season's promoted clubs; the claim, the planner and the evaluator all treated the files as wrong, and the
    mission ended with no forecast. The prompts already said members come from the data; a prompt rule was not enough.
    Logic: when any expected entity appears neither in the request nor in what the tools returned so far (case and spacing
    ignored), the whole list is dropped and expected_rows keeps its count. Decided from the stored history and the goal, so
    a replay builds the same arguments. Returns the arguments and the names that had no source.
    """
    if not isinstance(args, dict) or not isinstance(args.get("expected_entities"), list):
        return args, []
    seen = grounding._norm_name(grounding.evidence_text(history, goal))
    names = [n for n in args["expected_entities"] if isinstance(n, str) and n.strip()]
    unsourced = [n for n in names if grounding._norm_name(n) not in seen]
    if not unsourced:
        return args, []
    out = {k: v for k, v in args.items() if k != "expected_entities"}
    if names and not isinstance(out.get("expected_rows"), int):
        out["expected_rows"] = len(names)
    return out, unsourced


def _fill_data_end(name: str, args: Any, history: list[dict]) -> Any:
    """A web_research call without data_end gets the stored forecast's last point, so pages older than the data are marked.
    The planner often leaves it out. Derived from the history: a replay builds the same arguments."""
    if name != "web_research" or not isinstance(args, dict) or args.get("data_end"):
        return args
    end = prediction_quality.data_end(history)
    return {**args, "data_end": end} if end else args


def _drop_blank_keys(args: Any) -> Any:
    """Arguments without blank names.

    Motivation: baseline panel 2026-11-26 (CPI, NEM, AUUNEMP) called list_open_data_sources with {"": {}}, and the tool
    refused it as an unknown argument. A key with no name carries nothing the tool could read.
    Logic: top-level keys that are empty or only whitespace are dropped; everything else is passed as sent. Deterministic,
    so a replay builds the same arguments.
    """
    if not isinstance(args, dict):
        return args
    return {k: v for k, v in args.items() if not (isinstance(k, str) and not k.strip())}


def _repair_source(args: Any, history: list[dict]) -> Any:
    """A planner sometimes writes a run id that never existed (a model copies the shape of an id, not the id). When the
    named run has no such file on disk, the newest run of THIS mission that wrote the file stands in. Runs of other missions
    are never searched, so the repair cannot read someone else's data."""
    src = args.get("source") if isinstance(args, dict) else None
    if not isinstance(src, dict):
        return args
    want = str(src.get("file") or f"{OUT_DIR}/series.json")
    rid = str(src.get("run_id", ""))
    try:
        if rid and (SANDBOX_ROOT / rid / want).is_file():
            return args
    except (OSError, ValueError):
        pass
    for run, paths in reversed(_runs_with_outputs(history)):
        if want in paths and run != rid:
            return {**args, "source": {**src, "run_id": run}}
    return args


COVERAGE_TOOLS = ("forecast_report", "backtest_series", "timesfm_forecast", "panel_backtest")


def _coverage_note(obs: dict, history: list[dict]) -> str | None:
    """A forecast or backtest that covers fewer entities than the uploaded data holds says so where the planner reads it.
    Live Beijing rep4: one analyst's file of 3 of the 12 stations fed every backtest and the pack, and nothing said so."""
    if obs.get("tool") not in COVERAGE_TOOLS or obs.get("error"):
        return None
    k = contracts.result_entities(obs.get("result"))
    src = (obs.get("args") or {}).get("source")
    if k is None and isinstance(src, dict) and isinstance(src.get("name"), str):
        k = 1     # one entity picked from a panel file (live electricity rep5: MT_001's total was answered as the panel's)
    data = contracts.data_entity_count(history)
    if k is None or data is None or k >= data[0]:
        return None
    n, col = data
    cell = contracts.panel_build_cell(history)
    how = (f"one sandbox cell builds all {n}: {cell}" if cell else
           f"build all {n} with pl.panel(df, entity='{col}', time=..., value=...), save them with pl.save_panel in one run and "
           "pass that file")
    return (f"this result covers {k} of the {n} values of '{col}' in the uploaded data. If the goal is the whole panel, {how}; "
            "otherwise say which ones the answer covers and why")


def _act(ctx: Ctx, tool: Tool, name: str, args: dict, tool_names: Any = ()) -> dict:
    try:
        result = ctx.call(tool, args)
    except (BudgetExceeded, Cancelled, OutcomeUnknown, Paused, LeaseLost):
        # Control flow, not evidence: the runtime must see these. A lost lease is included: the renewal runs inside
        # Ctx.call, so before this it became a tool error and the loop went on writing after another runtime took the mission
        # (audit: goal.py:1177-1178, runtime HIGH).
        raise
    except ArgumentRejected as exc:
        # Round 3 (A5-12): a refused argument list is not a tool call and is not charged. Live: an "unknown arguments" error
        # was counted and the same invalid call was sent again.
        return {"kind": "tool", "tool": name, "args": args, "error": redact(str(exc), TOOL_ERROR_CHARS), "rejected": True}
    except Exception as exc:  # a tool failure is evidence for the planner; the ledger already recorded it
        return {"kind": "tool", "tool": name, "args": args, "error": redact(str(exc), TOOL_ERROR_CHARS)}
    full = result
    if tool.observe is not None:
        try:
            result = tool.observe(result)
        except Exception:  # a broken summariser must not hide the result from the planner
            pass
    _number_sources(ctx, result, full)
    obs = {"kind": "tool", "tool": name, "args": args, "result": result}
    # Round 4 (live Beijing and electricity panels, 2026-11-23): the summary cut the middle of long output, and
    # read_observation could only page the cut text, so analysts re-ran cells to see it. The full result is kept beside
    # the summary (hidden from every prompt by _view) for paging and grounding, unless it is very large.
    if result is not full and len(canonical(full)) <= FULL_KEEP_CHARS:
        obs["full"] = full
    # The hint is part of the observation only: the ledger keeps the tool's own result, so a replay reads the same rows.
    if (hint := tool_module_hint(result, tool_names)) is not None:
        obs["hint"] = hint
    return obs


_SOURCE_ID = re.compile(r"^S\d+$")


def _number_sources(ctx: Ctx, *results: Any) -> None:
    """Gives every web source in a tool result its mission-wide number, in place: the same address is the same S-number for
    the lead and every lane, in this call and all later ones. A fetched page (web_fetch) gets one too, so it can be cited.

    Motivation: live AURATE (round 20261128-063203). Each web_research call numbered its sources from S1, so a lane's
    "S1" pointed at the Bank of England page while the quote came from the RBA's Statement on Monetary Policy; the claim
    check read the wrong page and the answer's [S1] meant something different in every call.
    Logic: runs inside the act step, so the numbers are stored with the observation and a replay reads the same ones. The
    registry lives in the store (one row per mission and address). Event rows that carry a source_id are renumbered alike.
    """
    store, mid = getattr(ctx, "store", None), getattr(ctx, "mission_id", None)
    if store is None or mid is None or not hasattr(store, "source_numbers"):
        return
    holders: list[tuple[dict, str]] = []
    for res in results:
        if not isinstance(res, dict):
            continue
        for src in res.get("sources") or []:
            if isinstance(src, dict) and isinstance(src.get("url"), str) and src["url"]:
                holders.append((src, src.get("final_url") or src["url"]))
        if "sources" not in res and isinstance(res.get("url"), str) and isinstance(res.get("text") or res.get("passages"),
                                                                                    (str, list)):
            holders.append((res, res.get("final_url") or res["url"]))
    if not holders:
        return
    try:
        numbers = store.source_numbers(mid, [u for _, u in holders])
    except Exception:
        return            # numbering is a convenience for citations; it must never fail the tool call
    remap: dict[str, str] = {}
    for holder, url in holders:
        new = f"S{numbers[url]}"
        old = holder.get("id")
        if isinstance(old, str) and _SOURCE_ID.match(old):
            remap[old] = new
        holder["id"] = new
    for res in results:
        if isinstance(res, dict):
            for ev in res.get("events") or []:
                if isinstance(ev, dict) and ev.get("source_id") in remap:
                    ev["source_id"] = remap[ev["source_id"]]


def _status(ctx: Ctx, i: int, history: list[dict], items: list[dict], started: float) -> None:
    """One small event per step: where the mission stands (step, tool calls, time, checklist). The console and a reader
    can follow a long run from these without reading the history. Never raises: a status line must not stop the work."""
    try:
        done = sum(1 for it in items if it["status"] == "done")
        ctx.store.append_event(ctx.mission_id, "mission.progress", {
            "step": i + 1, "tool_calls": _calls_used(history), "delegated_calls": _delegated_calls(history),
            "elapsed_s": round(time.time() - started, 1),
            "checklist_done": done, "checklist_total": sum(1 for it in items if it["status"] != "optional"), "next": None})
    except Exception:
        pass


ERROR_STALL = 8      # identical failures in a row after which the loop stops repeating (live: 33 and 19 before this existed)

# Round 7 (2026-11-24, four workflow runs ended partial/stalled; GOAL.md open item "409 identical-output sandbox cells with
# different code"). The stall key used to hold a sandbox cell's code, so cells that printed and wrote the same thing were never a
# repeat. A sandbox cell is now keyed by what it produced: its ok flag, its printed text and its errors with run ids and layout
# removed, and each file it wrote by path and digest. The code still decides an exact repeat (_repeat_of). A cell that produced
# nothing (no print, no error text, no file) says nothing about progress, so it keeps the old key: its code and its arguments.
STALL_NOTICE_REPEATS = 1     # no-progress steps (repeats of the newest result) before the planner is told the result already exists.
                             # The stop comes at cfg.stall_window (3 identical calls by default: two repeats), so the notice is the
                             # one step the planner gets before the loop stops.
RUN_ID_ANY = re.compile(r"[0-9a-f]{32}")


def _outcome_key(obs: dict) -> str | None:
    """A digest of what a sandbox cell produced, or None when it produced nothing to compare or failed before it ran."""
    if obs.get("tool") != "sandbox_python" or obs.get("error") is not None:
        return None
    res = obs.get("full") if isinstance(obs.get("full"), dict) else obs.get("result")
    if not isinstance(res, dict):
        return None
    stdout = str(res.get("stdout") or "")
    stderr = str(res.get("stderr") or res.get("stderr_tail") or "")
    files: list[Any] = []
    for o in res.get("outputs") or []:
        if isinstance(o, dict) and isinstance(o.get("path"), str):
            files.append([o["path"], o.get("sha256") or o.get("bytes")])
        elif isinstance(o, str):
            files.append(o)          # a summary lists "path (N bytes)"
    if not (stdout.strip() or stderr.strip() or files):
        return None

    def norm(text: str) -> str:
        lines = [" ".join(ln.split()) for ln in text.splitlines() if ln.strip()]
        return RUN_ID_ANY.sub("<run>", "\n".join(lines))
    body = {"ok": res.get("ok") is True, "returncode": res.get("returncode"), "timed_out": bool(res.get("timed_out")),
            "stdout": norm(stdout), "stderr": norm(stderr), "files": sorted(files, key=str)}
    return "out:" + hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()


def _progress_key(obs: dict) -> str:
    """The key stall detection compares. A pointer carries the key of the call it points to; a sandbox cell that produced something
    is keyed by its outcome (so the same output from a different cell is no progress); anything else by its full signature."""
    if "outcome" in obs:
        return obs["outcome"]
    return _outcome_key(obs) or _signature(obs)


def _exact_run(history: list[dict]) -> list[dict]:
    """The newest tool calls in a row whose progress key equals the newest call's, newest first. One call is a run of one."""
    calls = [h for h in history if h.get("kind") == "tool"]
    if not calls:
        return []
    key, run = _progress_key(calls[-1]), []
    for h in reversed(calls):
        if _progress_key(h) != key:
            break
        run.append(h)
    return run


# Mission 9 (2026-11-26, live EPL 56465803). About 60 sandbox cells re-read the same carried files and printed the same standings
# table with small differences (a heading, a diagnostic line, a shorter print), so no outcome key matched and the stall rule
# waited until step 63 of 196. Near-duplicates are judged by what a cell reads and writes, the table shapes it prints, and its
# printed rows and words, not by its bytes.
NEAR_SIMILARITY = 0.85     # Jaccard of two cells' row tokens or word shingles, at or above which they are near-duplicates
NEAR_SHINGLE = 3           # words per shingle
_SHAPE = re.compile(r"\((\d+), (\d+)\)")                                        # a pandas-style shape, e.g. (11, 9)
_FILE_NAME = re.compile(r"[\w./-]+\.(?:csv|json|html?|txt|parquet|xlsx)\b")
_FILE_LINE = re.compile(r"^\s*(?:\S+\.(?:csv|json|html?|txt|parquet|xlsx)(?: \(\d+ bytes\))?|Files in\b.*|Available carried files\b.*)\s*$",
                        re.M)                                                    # a file-listing line, not a result
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z][a-z.'-]*|[^\sa-z\d]")


def _resolved(obs: dict, history: list[dict]) -> dict:
    """The call a pointer (repeat_of) points to, or the call itself. The position is 1-based in the full, unfiltered history."""
    pos = obs.get("repeat_of")
    if isinstance(pos, int) and 1 <= pos <= len(history):
        return history[pos - 1]
    return obs


def _sandbox_files(obs: dict, history: list[dict]) -> frozenset[str]:
    """The files a sandbox cell names in its code, and the files it wrote. A cell that names none is named by nothing."""
    src = _resolved(obs, history)
    args = src.get("args")
    code = str(args.get("code") or "") if isinstance(args, dict) else ""
    res = src.get("full") if isinstance(src.get("full"), dict) else src.get("result")
    written: list[str] = []
    for o in (res.get("outputs") or []) if isinstance(res, dict) else []:
        if isinstance(o, dict) and isinstance(o.get("path"), str):
            written.append(o["path"])
        elif isinstance(o, str):
            written.append(o.split(" (")[0])
    return frozenset(_FILE_NAME.findall(code)) | frozenset(written)


def _sandbox_new_content(obs: dict, history: list[dict], earlier: list[dict], *, new_name_only: bool = False) -> bool:
    """Whether a cell wrote content no earlier cell wrote.

    Motivation: replay of EPL 56465803 (tests/prophet_agent/evals): the re-parse cells wrote the same table under new names
    (pl_standings_2026_27_full.csv, then _clean.csv, both sha256 a9f0ca43), and a new name counted as progress, so the
    loop ran 14 times. Logic: an output is new when its sha256 is new; an output with no sha256 is new when its name is.
    With ``new_name_only`` an output must also have a new name: a rewrite of a file seen before (a running ledger.json)
    is judged by what the cell printed instead.
    """
    def outputs(h: dict) -> list[tuple[str, str]]:
        src = _resolved(h, history)
        res = src.get("full") if isinstance(src.get("full"), dict) else src.get("result")
        out = []
        for o in (res.get("outputs") or []) if isinstance(res, dict) else []:
            if isinstance(o, dict) and isinstance(o.get("path"), str):
                out.append((o["path"], str(o.get("sha256") or "")))
            elif isinstance(o, str):
                out.append((o.split(" (")[0], ""))
        return out

    seen_names, seen_digests = set(), set()
    for h in earlier:
        for name, digest in outputs(h):
            seen_names.add(name)
            if digest:
                seen_digests.add(digest)
    if new_name_only:
        return any(name not in seen_names and (not digest or digest not in seen_digests) for name, digest in outputs(obs))
    return any((digest not in seen_digests) if digest else (name not in seen_names) for name, digest in outputs(obs))


def _no_new_information(profile: dict, earlier: list[dict]) -> bool:
    """A cell whose printed table rows (or, with no rows, its word shingles) were nearly all printed by earlier cells that
    showed the same table shapes. Motivation: the EPL loop printed the same 11-club table between cells that differed in
    other ways, so no two neighbours were near-duplicates. Logic: coverage of the newest cell's rows by the union of earlier
    cells with the same shapes, at least NEAR_SIMILARITY; a cell that prints no table shape is never counted."""
    if not profile["shapes"]:
        return False
    same = [p for p in earlier if p["shapes"] == profile["shapes"]]
    if not same:
        return False
    key = "lines" if profile["lines"] else "shingles"
    mine = profile[key]
    if not mine:
        return False
    union = frozenset().union(*(p[key] for p in same))
    return len(mine & union) / len(mine) >= NEAR_SIMILARITY


_ARTEFACT = re.compile(r"\.(?:png|svg|pdf|docx|xlsx|html?|jpe?g)$", re.I)


def _new_artefact(obs: dict, history: list[dict], earlier: list[dict]) -> bool:
    """A chart or document file no earlier cell wrote: work for the answer, whatever the cell printed."""
    seen = set()
    for h in earlier:
        seen |= _sandbox_files(h, history)
    return any(_ARTEFACT.search(name) and name not in seen for name in _sandbox_files(obs, history))


def _stale_run(history: list[dict]) -> list[dict]:
    """The newest sandbox cells, newest first, that printed no new information compared with every cell before them.

    Motivation: replay of EPL 56465803: six cells in a row printed the same 11-club table; each also wrote a newly named
    assessment JSON, and a rule that compared only neighbours let the loop run on. Logic: a cell that printed only table
    rows already printed under the same shapes is stale. A cell that wrote a new chart or document, wrote a file with a new
    name and new content, failed, or printed new rows ends the run. A cell that printed no table shape is skipped.
    """
    calls = [h for h in history if h.get("kind") == "tool" and not h.get("rejected")]
    sandbox = [h for h in calls if h.get("tool") == "sandbox_python"]
    profiles = [(h, _sandbox_profile(h, history)) for h in sandbox]
    run: list[dict] = []
    for k in range(len(profiles) - 1, 0, -1):
        h, p = profiles[k]
        if p is None or (p["ok"] and not p["shapes"] and not _sandbox_new_content(h, history, [x for x, _ in profiles[:k]])):
            continue
        before = [h2 for h2, _ in profiles[:k]]
        earlier = [p2 for _, p2 in profiles[:k] if p2 is not None]
        if (not p["ok"] or _new_artefact(h, history, before) or _sandbox_new_content(h, history, before, new_name_only=True)
                or not _no_new_information(p, earlier)):
            break
        run.append(h)
    return run


def _row_lines(text: str) -> set[str]:
    """The table rows a cell printed, each as one normalised line (tokens joined), so a changed number is a new row."""
    out: set[str] = set()
    for ln in text.splitlines():
        toks = _TOKEN.findall(ln.lower())
        if sum(t[0].isdigit() for t in toks) >= 3 and any(t[0].isalpha() for t in toks):
            out.add(" ".join(toks))
    return out


def _row_tokens(text: str) -> set[str]:
    """The tokens of the lines that carry numbers and a word (table rows): numbers kept, layout and spacing dropped."""
    out: set[str] = set()
    for ln in text.splitlines():
        toks = _TOKEN.findall(ln.lower())
        if sum(t[0].isdigit() for t in toks) >= 3 and any(t[0].isalpha() for t in toks):
            out.update(toks)
    return out


def _sandbox_profile(obs: dict, history: list[dict]) -> dict | None:
    """What a sandbox cell produced, for near-duplicate checks, or None when it produced nothing to compare.

    Motivation: a repeat that changes a few words of the same table is still a repeat, and a cell that writes a new file or
    prints a new table shape is work. Run ids and file listings say nothing about the result, so they are removed first.
    Logic: the profile holds ok, the files (_sandbox_files), the table shapes printed, the row tokens and the word shingles of the
    normalised stdout and stderr. A pointer is resolved to the cell it points to, so a repeat keeps its profile.
    """
    src = _resolved(obs, history)
    if src.get("tool") != "sandbox_python" or src.get("error") is not None:
        return None
    res = src.get("full") if isinstance(src.get("full"), dict) else src.get("result")
    if not isinstance(res, dict):
        return None
    stdout = str(res.get("stdout") or "")
    stderr = str(res.get("stderr") or res.get("stderr_tail") or "")
    if not (stdout.strip() or stderr.strip() or _sandbox_files(src, history)):
        return None
    text = _FILE_LINE.sub("", RUN_ID_ANY.sub("<run>", stdout + "\n" + stderr))
    tokens = _TOKEN.findall(text.lower())
    return {"ok": res.get("ok") is True, "files": _sandbox_files(src, history),
            "shapes": tuple(sorted(set(_SHAPE.findall(stdout)))), "rows": frozenset(_row_tokens(text)),
            "lines": frozenset(_row_lines(text)),
            "shingles": frozenset(tuple(tokens[i:i + NEAR_SHINGLE]) for i in range(max(0, len(tokens) - NEAR_SHINGLE + 1)))}


def _jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _near_duplicate(a: dict, b: dict) -> bool:
    """Two sandbox profiles are near-duplicates when both ran the same way, print the same table shapes, and their rows or
    shingles overlap at least NEAR_SIMILARITY. The files are compared by the caller: a new file is new work."""
    if a["ok"] != b["ok"] or a["shapes"] != b["shapes"]:
        return False
    rows = _jaccard(a["rows"], b["rows"]) if a["rows"] and b["rows"] else 0.0
    return max(rows, _jaccard(a["shingles"], b["shingles"])) >= NEAR_SIMILARITY


def _near_run(history: list[dict]) -> list[dict]:
    """The newest sandbox cells that are near-duplicates of the newest one, newest first. Tool calls of other kinds and cells that
    produced nothing are skipped, not counted, so a re-parse with a fetch between its cells is still one loop; the first cell that
    is not near ends the run. A newest cell that names or writes a file no earlier cell named is progress, so it has no run."""
    calls = [h for h in history if h.get("kind") == "tool" and not h.get("rejected")]
    sandbox = [h for h in calls if h.get("tool") == "sandbox_python"]
    if not sandbox:
        return []
    newest = _sandbox_profile(sandbox[-1], history)
    if newest is None:
        return []
    earlier_names: set[str] = set()
    for h in sandbox[:-1]:
        earlier_names |= _sandbox_files(h, history)
    newest_obs = _resolved(sandbox[-1], history)
    code = str((newest_obs.get("args") or {}).get("code") or "") if isinstance(newest_obs.get("args"), dict) else ""
    # A file the code reads for the first time is new input; an output is new work unless it repeats content already written
    # under another name (EPL 56465803 replay: _full.csv and _clean.csv were the same table).
    if (frozenset(_FILE_NAME.findall(code)) - earlier_names
            or _sandbox_new_content(sandbox[-1], history, sandbox[:-1], new_name_only=True)):
        return []
    run = [sandbox[-1]]
    for h in reversed(sandbox[:-1]):
        p = _sandbox_profile(h, history)
        if p is None:
            continue
        if not _near_duplicate(newest, p):
            break
        run.append(h)
    return run


def _run_of_same_result(history: list[dict]) -> list[dict]:
    """The run the stall rule and the notice use: the longer of the exact run (same progress key) and the near-duplicate run."""
    exact = _exact_run(history)
    near = _near_run(history)
    stale = _stale_run(history)
    return max((near, stale, exact), key=len)


def _outcome_line(obs: dict) -> str:
    """One line that says what a call gave: its error, a failed cell's last stderr line, or a cell's first printed line."""
    if obs.get("error"):
        text, last = str(obs["error"]), True
    else:
        res = obs.get("full") if isinstance(obs.get("full"), dict) else obs.get("result")
        if not isinstance(res, dict):
            return ""
        if res.get("ok") is False:
            text, last = str(res.get("stderr") or res.get("stderr_tail") or ""), True
        else:
            text, last = str(res.get("stdout") or ""), False
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    return RUN_ID_ANY.sub("<run>", lines[-1] if last else lines[0])[:120]


def _stalled_on(history: list[dict], window: int) -> list[dict]:
    """The entries that made the run stall, newest first, for the message a person and the planner read. The sandbox run only
    counts when it reached the window; before, one lone cell was named when two other calls took turns, and a refused delegation
    was reported as the last tool call (audit 2026-12-22)."""
    if _delegate_loop(history):
        return history[-DELEGATE_REFUSALS_STALL:][::-1]
    same = _run_of_same_result(history)
    if len(same) >= window:
        return same
    calls = [h for h in history if h.get("kind") == "tool" and not h.get("rejected")][-window:][::-1]
    keys = [_progress_key(h) for h in calls]
    if window >= 3 and len(calls) == window and len(set(keys)) == 2 and all(a == b for a, b in zip(keys, keys[2:])):
        return calls
    return same


def _stall_label(run: list[dict], history: list[dict] | None = None) -> str:
    """Names the repeated step: its tool, the step it first ran at, and what that call gave (a run is newest first). Two calls
    that took turns are both named."""
    kinds = list(dict.fromkeys(str(h.get("tool") or h.get("kind")) for h in run))
    if len(run) >= 3 and len(kinds) == 2:
        return f"{kinds[1]} and {kinds[0]} taking turns, last at step {run[0].get('step', '?')}, each giving what it gave before"
    # A pointer to an earlier call carries no output of its own: the call it points to does.
    calls = [_resolved(h, history or []) for h in run]
    src = next((h for h in reversed(calls) if "result" in h or "error" in h), run[-1])
    line = _outcome_line(src)
    label = f"{src.get('tool') or src.get('kind')} at step {src.get('step', '?')}" + (f", which gave: {line}" if line else "")
    missing = _missing_file_line(src)
    return label + (f", and reported: {missing}" if missing and missing not in label else "")


def _stall_notice(history: list[dict], next_item: str | None) -> str | None:
    """The planner's note once the newest result has repeated STALL_NOTICE_REPEATS times: the result already exists, and an
    unfinished checklist item is named as information. Derived from the history, so a resumed run sees it."""
    run = _run_of_same_result(history)
    if len(run) < 1 + STALL_NOTICE_REPEATS:
        return None
    todo = (f"One unfinished item is still open: {next_item}." if next_item else
            "A different step of the goal, or finish with what is found, is still available.")
    same = "the same" if all(_progress_key(h) == _progress_key(run[-1]) for h in run) else "nearly the same"
    files = set.intersection(*(set(_sandbox_files(h, history)) for h in run)) if run[0].get("tool") == "sandbox_python" else set()
    named = (" Each call reads or writes " + ", ".join(sorted(files)[:6]) + " and prints the same table shape.") if files else ""
    return ("Stall notice: the last " + str(len(run)) + " calls gave " + same + " result as " + _stall_label(run, history) + "." + named +
            " That result already exists. Other arguments, another tool, and finish stay available. " + todo +
            " If the same result comes back again, the run is stopped with what it has found.")


DELEGATE_REFUSALS_STALL = 4   # refused delegations in a row (same refusal) that end a run as stalled


def _delegate_loop(history: list[dict]) -> bool:
    """The newest DELEGATE_REFUSALS_STALL entries are the same refused delegation. A refusal is not a tool call, so _stalled
    never saw it: an Ollama mission asked for another analyst 214 times after the sub-agent limit, for an hour, until its time
    allowance ended it (measured 2026-12-04)."""
    tail = history[-DELEGATE_REFUSALS_STALL:]
    return (len(tail) == DELEGATE_REFUSALS_STALL and all(h.get("kind") == "delegate" and h.get("error") for h in tail)
            and len({h["error"] for h in tail}) == 1)


def _stalled(history: list[dict], window: int) -> bool:
    """Stalled when the newest ``window`` tool calls are the same call with the same outcome (run ids aside), or when the newest
    ERROR_STALL calls failed the same way even with different code: the planner is not converging. Two calls taking turns
    (A, B, A with a window of 3; A, B, A, B with 4) are a loop too when each returns the same outcome it returned before:
    a call that changed nothing it reads back is not progress. The outcome is compared by _progress_key, so the same output
    from a different sandbox cell is no progress either.
    A refused argument list ("rejected") is not a call: it is not charged, and it is not counted here either (GOAL.md
    defect 5). Before, the same invalid call sent again reached ERROR_STALL and stopped the mission as stalled."""
    full, history = history, [h for h in history if not h.get("rejected")]
    if _error_run(history) >= ERROR_STALL:
        return True
    # Mission 9: `window` sandbox cells that are near-duplicates of the newest one (same files, shapes and rows) are the same loop.
    # The pointers are resolved against the full history, so the positions they carry still point at the right calls.
    tool_obs = [h for h in history if h.get("kind") == "tool"]
    # Round 20261201-105237 (AURATE): three failing cells made a near-duplicate run, and every later call (backtest_series,
    # driver_scan, forecast_report) was judged a stall again, because the newest cells were still that run. The two pivots
    # were spent on progress and the mission ended. The sandbox rules judge a new cell, so they apply when the newest call is one.
    if tool_obs and tool_obs[-1].get("tool") == "sandbox_python" and (len(_near_run(full)) >= window
                                                                     or len(_stale_run(full)) >= window):
        return True
    if len(tool_obs) < window:
        return False
    last = [_progress_key(h) for h in tool_obs[-window:]]
    if len(set(last)) == 1:
        return True
    return window >= 3 and len(set(last)) == 2 and all(last[k] == last[k - 2] for k in range(2, len(last)))


# Mission GOLD (2026-12-22): the evaluator accepted the answer, a check sent it back for one fault, and the evaluator, not told it had
# accepted the rest, then refused five times on demands of its own. The answer that left was worse than the one accepted.
ACCEPTED_NOTE = (" The evaluator accepted the answer apart from this. The rest of the answer can stay.")


def _may_block_again(history: list[dict], blocked: list[dict]) -> bool:
    """Another repair round for a blocked answer while the failing checks keep changing, at most MAX_CONTRACT_BLOCKS."""
    earlier = [tuple(sorted(h["contract"])) for h in history if h.get("kind") == "evaluation" and h.get("contract")]
    if len(earlier) >= MAX_CONTRACT_BLOCKS:
        return False
    now = tuple(sorted(c["name"] for c in blocked))
    recent = earlier[-(SAME_BLOCKS_TO_STOP):]
    if not (len(recent) == SAME_BLOCKS_TO_STOP and all(r == now for r in recent)):
        return True
    # Round 20261130-221938 (VNUNEMP): fundamentals_covered failed on three finishes. The first two said "no driver map" and
    # "0 of 2 scenarios"; the driver map was then recorded, so the third named only the scenarios, with the exact call to make.
    # By name it was the same failure, so the mission left partial one call short. Same name with a different list of what is
    # missing is progress, and the cap above still bounds the rounds.
    summary = contracts.summarise(blocked)
    last = [h for h in history if h.get("kind") == "evaluation" and h.get("contract")][-1]
    stored = str(last.get("missing") or "")
    return bool(stored) and summary not in stored


LEAD_PIVOT_NOTE = ("This path is exhausted. Another source or method for the open item, a "
                   "fan-out of research lanes on the open question (action lanes, each lane a different angle), a question "
                   "to the person if a decision blocks you, or finish when the checks can pass, are all still available.")
# A sub-agent cannot start lanes or ask the person, so its pivot names what it can do.
# Round 20261204-232717 (AURATE): nine repeat stops in one mission, after this note said "Read that result" and named no tool, as
# the call note had. The note names read_observation and the step.
SUB_PIVOT_NOTE = ("You sent a call you had already made, and it gave the same result: that result is at step N in your evidence, "
                  "with what it read listed under 'delivered'. read_observation can read that step again. "
                  "Other wording, another source, a listed page, or a finish with your report of what you found "
                  "and what you could not, are all still available.")
LAST_TURN = True       # after the changes of strategy, a stalled lead gets one turn to record its impact map and finish
# Live goals of 2026-12-23: three of four stopped on a repeated step, and none of those had recorded the map it records just
# before finishing.
LAST_TURN_NOTE = ("This is your last turn: the same step keeps coming back, so the run is about to be written up. "
                  "If the answer rests on outside factors and you have not recorded them, you can record them with driver_map "
                  "(action record). A finish with your conclusion from what you have, naming what is missing, stays on offer.")
MAP_REMINDER = True    # a lead whose plan rests on outside factors is told that none are recorded; finish is not intercepted
# Live goals of 2026-12-24: three of four finished without an impact map. Advice, not a check: the lead may finish without a map.
MAP_NOTE = ("Your plan says this question rests on outside factors, and none are recorded. If they matter to the answer, "
            "driver_map (action record) is the usual way to record them. If they do not, you can finish without a map.")
MAX_SUB_PIVOTS = 2     # pivots without progress between them before a sub-agent's report is written from what it has
SUB_REPEAT_RUN = 2     # answered repeats with no new successful call between them that count as a sub-agent stall
SUB_REJECTED_FINISHES = 2   # finishes of a sub-agent judged short before it hands back what it has, marked partial


def _pivot(history: list[dict], why: str, repeated: str = "", note: str = LEAD_PIVOT_NOTE, limit: int | None = None,
           since_progress: bool = False) -> bool:
    """Turn a stop into a change of strategy while pivots remain. Returns True when a pivot was added. ``limit`` defaults to
    MAX_PIVOTS read at call time. With ``since_progress`` only pivots after the agent's last new successful call count: a
    lane that found something after a pivot has earned its allowance back (Mission 16)."""
    window = history[_last_progress(history) + 1:] if since_progress else history
    if sum(1 for h in window if h.get("kind") == "pivot") >= (MAX_PIVOTS if limit is None else limit):
        return False
    history.append({"kind": "pivot", "why": why, **({"repeated": repeated} if repeated else {}), "note": note})
    return True


PARTIAL_SOURCES = 15   # sources a partial report lists
SUB_CONTINUES = 1      # further parts a sub-agent gets when its allowance ran out while it was still finding things
SUB_PROGRESS_CALLS = 4  # own successful, non-repeated tool calls in a part that count as still finding things
SUB_STALL_NOTE = ("You were stopped for repeating calls that gave nothing new, so you get one more part. The dead ends "
                  "are listed below. Other sites, other tools, and finish with your report of what you found and what you "
                  "could not, stay available.")
DEAD_ENDS = 8


def _stall_resume_note(history: list[dict]) -> str:
    """The note a lane stopped for repeating gets for its one more part: the calls that failed or gave nothing new, named.

    Panel rounds 20261206-194609 and -214221: 19 of 73 lanes ended partial on repeats, and the pivot notes did not change what
    the model sent. Claude Code hands such a child's work back and lets the parent resume it by id; here the lane resumes
    once on its own, with its evidence kept and its dead ends in front of it. Read from the stored history, so a replay agrees."""
    ends: list[str] = []
    for h in history:
        if h.get("kind") != "tool" or h.get("seeded"):
            continue
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        if h.get("error") and not h.get("rejected"):
            what = args.get("url") or ", ".join(str(q) for q in (args.get("queries") or [])[:2]) or h.get("tool")
            line = f"{h.get('tool')} {str(what)[:110]}: {str(h.get('error'))[:70]}"
        elif h.get("repeat_of") is not None:
            what = args.get("url") or ", ".join(str(q) for q in (args.get("queries") or [])[:2]) or ""
            line = f"{h.get('tool')} {str(what)[:110]}: sent again, same result"
        else:
            continue
        if line not in ends:
            ends.append(line)
    return SUB_STALL_NOTE + ("\nDead ends:\n- " + "\n- ".join(ends[-DEAD_ENDS:]) if ends else "")


SUB_CONTINUE_NOTE = ("Your step allowance ran out while you were still finding things, so you get one more part. Your earlier "
                     "steps are above. The most important open item is still open. You can finish with "
                     "your report of what you found and what you could not.")


def _untried_step(verdict: dict, history: list[dict]) -> dict | None:
    """The untried step a sub-agent evaluator named, when it is one: a tool name and a description, and not a call already
    made with the same description in its arguments. Derived from the stored verdict and history, so a replay agrees."""
    step = verdict.get("untried_step")
    if not isinstance(step, dict):
        return None
    tool, what = str(step.get("tool") or "").strip(), " ".join(str(step.get("what") or "").split()).lower()
    if not tool or len(what) < 4:
        return None
    if _step_made(tool, what, history):
        return None
    return step


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9.%-]*", text.lower())


def _step_made(tool: str, what: str, history: list[dict]) -> bool:
    """Whether a call of ``tool`` already carried the step's description as a whole phrase of at least two words (Mission 17
    review: a bare substring let a generic "2027" match any call that mentioned the year)."""
    want = _words(what)
    if len(want) < 2:
        return False
    phrase = " ".join(want)
    for h in history:
        if h.get("kind") == "tool" and h.get("tool") == tool:
            if f" {phrase} " in " " + " ".join(_words(canonical(h.get("args")))) + " ":
                return True
    return False


def _step_already_made(verdict: dict, history: list[dict]) -> bool:
    """Whether the evaluator's untried step is a call the evidence shows was made (same tool, its description in the args)."""
    step = verdict.get("untried_step")
    if not isinstance(step, dict) or not str(step.get("tool") or "").strip():
        return False
    return _step_made(str(step["tool"]).strip(), " ".join(str(step.get("what") or "").split()).lower(), history)


def _is_progress(h: Any) -> bool:
    """A new successful tool call of the agent's own: not seeded, not an answered repeat, not failed."""
    return (isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded") and "result" in h and not h.get("error")
            and not h.get("repeat_of") and not str(h.get("note") or "").startswith("this call was already")
            and not (isinstance(h.get("result"), dict) and h["result"].get("ok") is False))


def _last_progress(history: list[dict]) -> int:
    """The 0-based index of the last progress call, or -1."""
    for k in range(len(history) - 1, -1, -1):
        if _is_progress(history[k]):
            return k
    return -1


def _repeats_since_progress(history: list[dict]) -> int:
    """Answered repeats (not refused ones) after the last progress call."""
    return sum(1 for h in history[_last_progress(history) + 1:]
               if h.get("kind") == "tool" and h.get("repeat_of") is not None and not h.get("rejected"))


def _own_progress(part: list[dict]) -> int:
    """Successful tool calls of a sub-agent's own in one part: not seeded from the lead, not an answered repeat, not failed."""
    return sum(1 for h in part if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded")
               and "result" in h and not h.get("error") and not h.get("repeat_of")
               and not str(h.get("note") or "").startswith("this call was already")
               and not (isinstance(h.get("result"), dict) and h["result"].get("ok") is False))


def _delivers(verdict: dict) -> bool:
    """False when a refused finish hands the lead nothing: every criterion marked not_met, and no figure or finding listed.

    Panel round 20261212-112146 (AURATE): successor lane a18 finished twice with "No monthly financial conditions series ...
    have been retrieved", every criterion not_met and no figure or finding. The second refusal made it met with limits, and a
    met successor supersedes its predecessor, so a14's partial report (the pages it read) was marked replaced by a report
    holding nothing. A finish that delivers nothing is handed back partial, with what the lane read, never met."""
    marks = {str(c.get("status")) for c in verdict.get("criteria") or [] if isinstance(c, dict)}
    return not (marks == {"not_met"} and not verdict.get("figures") and not verdict.get("findings"))


def _stall_settles(verdict: dict, history: list[dict]) -> str | None:
    """The answer a stalled sub-agent ends met with, or None to end it partial.

    Panel round 20261206-160415: 11 lanes ended partial on repeats. In each one the lane had researched its brief and
    asked to finish; the evaluator then named one more item (the RBA's Table 5.1, a FRED page behind a block) and the lane
    re-sent the call that had already failed to give it until the repeat rule stopped it, and its findings went back marked
    incomplete. Claude Code and Codex hand back a child's work at its limit with what is missing stated; here a lane whose
    stall evaluation judged the findings enough, or which had already asked to finish, ends met with the gap as its limits,
    when its answer is written and every figure in it was printed by its own calls. A lane that never asked to finish and
    is judged short stays partial."""
    answer = str(verdict.get("answer") or "").strip()
    if not answer or verdict.get("verdict") == "impossible":
        return None
    asked_to_finish = any(isinstance(h, dict) and h.get("kind") == "evaluation" for h in history)
    if verdict.get("verdict") != "met" and not asked_to_finish:
        return None
    if _own_progress(history) < 1 or unverified(answer, history, ""):
        return None
    return answer


def partial_report(history: list[dict], why: str, assessment: str = "", draft: str = "") -> str:
    """The report of a sub-agent that stopped before meeting its brief, from its own steps.

    Motivation vs Logic
    Motivation: of 67 sub-agents in rounds 20261201-100524 and -105237, 31 stalled, 16 ended at their step limit and five came
    back with no report at all ("gave no written answer"); one stalled lane came back with the lead's forecast. Claude Code
    (2.1.304, read from the shipped bundle) never returns nothing: a sub-agent at its turn limit hands back its last text under
    "The text below is PARTIAL output", or says it "was still calling tools and had produced no report".
    Logic: say it is partial and why, give the evaluator's last reading and the draft when there is one, then list what the
    sub-agent's own calls read (seeded results from the lead are left out) and the pages it could not read. Every line comes
    from stored results, so the lead can cite the sources and nothing here is a figure no tool printed."""
    own = [h for h in history if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded")
           and "result" in h and not h.get("repeat_of") and not str(h.get("note") or "").startswith("this call was already")]
    read: dict[str, str] = {}
    failed: list[str] = []
    files: list[str] = []
    for h in own:
        res = h.get("result") if isinstance(h.get("result"), dict) else {}
        for src in res.get("sources") or []:
            if isinstance(src, dict) and src.get("id") and src["id"] not in read:
                url = str(src.get("final_url") or src.get("url") or "")
                read[src["id"]] = (f"{src['id']} ({src.get('date') or 'undated'}) {str(src.get('title') or src.get('name') or '')[:100]}"
                                   f" {url}").strip()
        if h.get("tool") == "web_fetch" and (res.get("url") or res.get("final_url")):
            sid = str(res.get("source_id") or res.get("id") or res.get("url"))
            read.setdefault(sid, f"{sid if sid != res.get('url') else ''} {str(res.get('title') or '')[:100]} "
                                 f"{res.get('final_url') or res.get('url')}".strip())
        if res.get("dataset_id"):
            files.append(f"{res.get('name') or res.get('file') or res['dataset_id']} from "
                         f"{res.get('source') or res.get('url') or h.get('tool')}"[:200])
        for f in res.get("failed") or []:
            if isinstance(f, dict) and f.get("url"):
                failed.append(f"{str(f['url'])[:120]}: {str(f.get('why') or '')[:80]}")
    tools = sorted({str(h.get("tool")) for h in own})
    parts = [f"PARTIAL REPORT: this sub-agent stopped before meeting its brief because {why}. Treat it as incomplete."]
    # What it found comes first: with twenty reports side by side each is cut to about a thousand characters, and the reading of
    # what was missing took more than half of that (BTC, 2026-12-22: the lead sent new researchers after findings it already had).
    if str(draft).strip():
        parts.append("Draft findings:\n" + str(draft).strip())
    if str(assessment).strip():
        parts.append("Last assessment of what is missing: " + str(assessment).strip())
    if read:
        parts.append(f"Sources its own calls read ({len(read)}):\n" + "\n".join(f"- {v}" for v in list(read.values())[:PARTIAL_SOURCES]))
    elif not files:
        parts.append("Its own calls read no source." if own else "It made no tool call of its own.")
    if files:
        parts.append("Data files it downloaded:\n" + "\n".join(f"- {f}" for f in list(dict.fromkeys(files))[:PARTIAL_SOURCES]))
    if failed:
        parts.append("Pages it could not read:\n" + "\n".join(f"- {f}" for f in list(dict.fromkeys(failed))[:8]))
    if tools:
        parts.append("Tools it used: " + ", ".join(tools) + ".")
    return "\n\n".join(parts)


def _tag_auto(delegated: list[dict], plan: dict) -> None:
    """Marks each sub-agent record the harness started with the trigger that started it: the task's own tag when the plan
    sent several at once (the dimension researchers), else the plan's."""
    tasks = plan.get("tasks") if isinstance(plan.get("tasks"), list) else []
    for k, d in enumerate(delegated):
        if d.get("kind") == "subagent":
            own = tasks[k].get("auto") if k < len(tasks) and isinstance(tasks[k], dict) else None
            d["auto"] = own or plan["auto"]


def one_handover(plan: dict, history: list[dict]) -> dict:
    """The work a plan hands out, whichever field the lead wrote it in: ``task``, ``tasks`` or ``lanes``.

    Comparison run, 2026-12-22: 21 of 31 delegations filled ``lanes`` beside ``tasks`` or instead of it. Lanes sent as a
    delegate were refused, and a lane beside a task was dropped without a word, so the lead lost the step or the work. What is
    meant is clear, so it runs: up to four pieces side by side as tasks, more than that (or lanes alone) as lanes. A piece
    written in two fields runs once. A resume with no task means the agent goes on with the brief it had."""
    if plan.get("action") not in ("delegate", "lanes"):
        return plan

    def pieces(key: str) -> list[dict]:
        raw = plan.get(key)
        return [t for t in raw if isinstance(t, dict) and str(t.get("task") or "").strip()] if isinstance(raw, list) else []

    def text(piece: dict) -> str:
        return " ".join(str(piece["task"]).split()).lower()

    single, ident = str(plan.get("task") or "").strip(), str(plan.get("resume") or "")
    tasks, spread = pieces("tasks"), pieces("lanes")
    if not single and not tasks and not spread and ident:
        earlier = next((h for h in reversed(history) if isinstance(h, dict) and h.get("kind") == "subagent"
                        and str(h.get("agent_id")) == ident and str(h.get("task") or "").strip()), None)
        return {**plan, "action": "delegate", "task": str(earlier["task"])} if earlier else plan
    if not spread or (plan["action"] == "lanes" and not tasks):
        return plan
    if single and not tasks and len(spread) == 1:      # with several lanes, a lone task is the heading over them
        tasks = [{k: plan[k] for k in SPEC_KEYS if plan.get(k)}]
    known = {text(t) for t in tasks}
    extra = [t for t in spread if text(t) not in known]
    rest = {k: v for k, v in plan.items() if k not in ("tasks", "lanes", *SPEC_KEYS)}
    if not tasks and len(extra) > 1 or len(tasks) + len(extra) > agents.MAX_PARALLEL:
        return {**rest, "action": "lanes", "lanes": [{k: v for k, v in t.items() if k != "resume"} for t in tasks] + extra}
    return {**rest, "action": "delegate",
            "tasks": tasks + [{**t, "agent_type": t.get("agent_type") or "researcher"} for t in extra]}


def also_handed_out(plan: dict) -> dict | None:
    """The research a tool call was sent together with, as the delegation it stands for, or None.

    Housing, 2026-12-22: the lead called a tool and listed five researchers in the same step ("in parallel, I'm launching 5
    research lanes"). The call ran, the researchers were dropped without a word, and it took three such steps before any
    started. One task beside a call only describes the call, so it takes two to count, and so does a list that writes the same
    call out page by page: GOLD (2026-12-22) sent ten researchers to "read_observation step 17 page 1" to 10, which only the lead can read."""
    if plan.get("action") != "call_tool":
        return None
    for key in ("lanes", "tasks"):
        raw = plan.get(key)
        briefs = [t for t in raw if isinstance(t, dict) and str(t.get("task") or "").strip()] if isinstance(raw, list) else []
        briefs = [t for t in briefs if str(t["task"]).split()[0].strip("`'\"(:,.") != plan.get("tool")]
        if len(briefs) > 1:
            return {"action": "lanes" if key == "lanes" else "delegate", key: briefs,
                    "rationale": str(plan.get("rationale") or "sent together with the last tool call")}
    return None


def new_work_ids(plan: dict, history: list[dict]) -> dict:
    """A delegation whose ``resume`` holds an id no sub-agent was ever given is new work, so the id is dropped.

    Mission SOCIALBAN (2026-12-22): the lead numbered its first four researchers a1 to a4 in ``resume``. Nothing existed to
    resume, all four were refused, and the mission went on with one researcher. A label that matches no id while sub-agents
    exist stays: the lead may mean one of them, and the refusal lists them. An earlier turn's id (t2.a1) is looked up later."""
    if plan.get("action") != "delegate":
        return plan
    issued = {str(h.get("agent_id")) for h in history if isinstance(h, dict) and h.get("kind") == "subagent"}

    def clean(spec: Any) -> Any:
        ident = str(spec.get("resume") or "") if isinstance(spec, dict) else ""
        if not ident or ident in issued or TURN_AGENT.fullmatch(ident) or (issued and not re.fullmatch(r"a\d+", ident)):
            return spec
        return {k: v for k, v in spec.items() if k != "resume"}

    plan = clean(plan)
    if isinstance(plan.get("tasks"), list):
        tasks, taken = [], set()
        for task in (clean(t) for t in plan["tasks"]):
            # Tasks of one call run at the same time and an agent does one job at a time, so the first task that names it
            # keeps it and the others go to new agents. Mission HOUSING (2026-12-22) sent three tasks to a1 together; all
            # three wrote one transcript, the records collided and the mission failed.
            ident = str(task.get("resume") or "") if isinstance(task, dict) else ""
            if ident and ident in taken:
                task = {k: v for k, v in task.items() if k != "resume"}
            taken.add(ident)
            tasks.append(task)
        plan = {**plan, "tasks": tasks}
    return plan


SPEC_KEYS = ("task", "agent_type", "deliverable", "constraints", "tools", "resume", "name", "why", "done_when")


def _specs(plan: dict) -> list[dict]:
    """The delegations in a plan: ``tasks`` (parallel) or the single ``task`` with its optional fields."""
    raw = plan.get("tasks")
    if isinstance(raw, list) and raw:
        return [{k: t.get(k) for k in SPEC_KEYS} for t in raw if isinstance(t, dict)][: agents.MAX_PARALLEL]
    return [{k: plan.get(k) for k in SPEC_KEYS}]


def _brief(spec: dict, agent: agents.AgentType, agent_id: str, resumed: bool,
           sibling_tasks: list[dict] | None = None, decisions: list[str] | None = None,
           budget: dict | None = None) -> str:
    """What a sub-agent works from. It does not see the parent's conversation, so the brief carries the task, the shape of
    the answer, the boundaries and how to use its notes."""
    deliverable = str(spec.get("deliverable") or "").strip() or (
        "A short report: what you found with the figures your tools printed, what you recommend and why, and any file you "
        "wrote as run id and path. Say plainly what you could not establish.")
    parts = [f"You are sub-agent {agent_id} (type {agent.name}) working for a lead agent. {agent.role}",
             f"Task: {str(spec['task']).strip()}", f"Return: {deliverable}"]
    if str(spec.get("constraints") or "").strip():
        parts.append(f"Boundaries: {str(spec['constraints']).strip()}")
    # Mission 17: what counts as done, the person's decisions and the budget with its stop rules (runtime/a2a.py).
    parts.extend(a2a.brief_sections(spec, decisions or [], budget or {"steps": agent.steps, "parts": SUB_CONTINUES,
                                                                          "repeat_run": SUB_REPEAT_RUN}))
    if sibling_tasks:
        siblings = []
        for sibling in sibling_tasks:
            task = " ".join(str(sibling.get("task") or "").split())
            if task:
                sibling_id = " ".join(str(sibling.get("id") or "").split())
                name = " ".join(str(sibling.get("name") or "").split())
                label = ": ".join(part for part in (sibling_id, name) if part)
                siblings.append(f"- {label + ': ' if label else ''}{task[:200]}")
        if siblings:
            parts.append("Other lanes cover:\n" + "\n".join(siblings))
    parts.append("When you finish, write the whole report in conclusion: it goes to the lead as you wrote it. Answer the task "
                 "first, then what supports it and what speaks against it, then what you could not establish, what you tried and the "
                 "nearest substitute. Give only figures a tool printed.")
    parts.append("Put each claim you rely on on its own line, in this form: CLAIM | value=<the value as the page prints it> | "
                 "unit=<unit> | as_of=<date the source gives> | entity=<what it is about> | source_id=<the S-id of the source> | "
                 "quote=\"<the words of the page around the value, copied exactly>\". Add locator=<a label next to the quote> only "
                 "when the value appears more than once on that page. A claim without a quote from a page a tool read is not checked.")
    parts.append("You do not see the lead agent's conversation: this brief and the context below are all you have. Your notes are the place for "
                 "anything you must not lose (a decision, a run id and file, open questions). Report only "
                 "figures a tool printed. The lead agent reads your final report and nothing else; it can read your notes.")
    parts.append("context_files holds durable Markdown findings and decisions in folders; listing and searching it after "
                 "compaction is the usual way back to them. Your own scope and shared are writable. Use agent_messages action=roster to discover "
                 "siblings, action=report to read what a finished one handed over, and send findings or questions to their IDs or main. You can keep working while awaiting replies.")
    if resumed:
        parts.append("You are continuing earlier work: your earlier steps are in the evidence. Build on them.")
    return "\n\n".join(parts)


MAIN_CLOSE = {"met": "completed", "checkpoint": "checkpoint", "partial": "partial", "stalled": "partial",
              "impossible": "partial", "budget": "partial", "cancelled": "cancelled", "failed": "failed",
              "outcome_unknown": "outcome_unknown"}


def _close_main(ctx: Ctx, status: Any) -> None:
    """Mirror the lead's outcome onto its own agent session (Mission 17, audit: "main" was created running and never closed,
    so the roster showed a finished mission's lead as running). Never raises: the session row is a mirror, not the result."""
    try:
        from prophet_agent.runtime.agent_sessions import AgentSessions
        sessions = AgentSessions(ctx.store)
        if sessions.get(ctx.mission_id, "main")["status"] == "running":
            sessions.transition(ctx.mission_id, "main", MAIN_CLOSE.get(str(status), "partial"))
    except Exception:  # noqa: BLE001 - no lead session (collaboration off) or a store without the table
        pass


def _child_brief(spec: dict, agent: agents.AgentType, agent_id: str, resumed: bool, history: list[dict], cfg: GoalConfig,
                 siblings: list[dict] | None = None) -> str:
    """The one brief a child is registered and run with: the person's decisions from the lead's history and the budget
    from the config, so the roster row written before the run and the run itself agree (SessionConflict otherwise)."""
    cap = cfg.child_segments if cfg.collaboration else SUB_CONTINUES
    return _brief(spec, agent, agent_id, resumed, siblings, decisions=_decisions(history),
                  budget={"steps": agent.steps, "parts": cap, "repeat_run": SUB_REPEAT_RUN})


def _files_of(evidence: list[dict]) -> list[str]:
    """Files a sub-agent's analysis cells wrote, as run_id:path, so the lead agent can carry them into its own cells."""
    out: list[str] = []
    for h in evidence:
        res = h.get("result") if h.get("kind") == "tool" else None
        if isinstance(res, dict) and res.get("run_id") and isinstance(res.get("outputs"), list):
            for o in res["outputs"]:
                out.append(f"{res['run_id']}:{str(o).split(' (')[0]}")
    return out[:30]


def _notes_for(ctx: Ctx, scope: str):
    from prophet_agent.tools.notes_tool import NOTES_SPEC, notes_tool
    from prophet_agent.tools import spec_doc
    from dataclasses import replace
    return replace(notes_tool(ctx.store, ctx.mission_id, scope), doc=spec_doc(NOTES_SPEC), title=NOTES_SPEC["title"],
                   activity=NOTES_SPEC["activity"])


def _context_for(ctx: Ctx, scope: str):
    from prophet_agent.tools.context_tool import CONTEXT_FILES_SPEC, context_files_tool
    from prophet_agent.tools import spec_doc
    return replace(context_files_tool(ctx.store, ctx.mission_id, scope), doc=spec_doc(CONTEXT_FILES_SPEC))


def _messages_for(ctx: Ctx, scope: str):
    from prophet_agent.runtime.agent_sessions import AgentSessions
    from prophet_agent.tools.agent_messages_tool import AGENT_MESSAGES_SPEC, agent_messages_tool
    from prophet_agent.tools import spec_doc
    return replace(agent_messages_tool(AgentSessions(ctx.store), ctx.mission_id, scope), doc=spec_doc(AGENT_MESSAGES_SPEC))


SEED_RESULTS = 12    # the lead's most recent tool results a new analyst starts with


def seed_history(history: list[dict]) -> list[dict]:
    """The lead's tool results a new analyst starts with, marked seeded. Pointers, rejected calls and the lead's own
    repeats are left out. The most recent SEED_RESULTS are kept, so the analyst's prompt does not grow with the run."""
    usable = [h for h in history if h.get("kind") == "tool" and "result" in h and not h.get("repeat_of")
              and not h.get("rejected") and "error" not in h]
    # Mission 17 (review): the seeds kept the lead's step numbers, but read_observation pages by position in the sub-agent's
    # own history, so "step 5" on a seeded line paged a different call. A seed's step is its position.
    return [{**h, "seeded": True, "step": k + 1} for k, h in enumerate(usable[-SEED_RESULTS:])]


def _agent_started(ctx: Ctx, agent_id: str, agent_type: str, spec: dict, lane: bool) -> None:
    """One ``agent.started`` event per sub-agent, so the console can show a running lane's brief before its report exists.
    Written once: a resumed run that replays the agent finds the event and writes nothing. Never raises."""
    try:
        ctx.store.append_event_once(ctx.mission_id, "agent.started", {
            "agent_id": agent_id, "agent_type": agent_type, "task": str(spec.get("task") or "")[:2000],
            "deliverable": str(spec.get("deliverable") or "")[:600], "lane": lane, "resumed": bool(spec.get("resume")),
            "name": str(spec.get("name") or "")[:60]},
            key="agent_id")
    except Exception:
        pass


def _gated_history(history: list[dict], depth: int) -> list[dict]:
    """What the forecast evidence gates judge. A sub-agent starts with the lead's tool results, forecasts included; without this
    a research lane, which has no sandbox and makes no forecast, was held to "the dataset scan was saved" and ended partial
    (panel round 20261206-160415: 12 of 14 non-met lanes on SPX and gold). A sub-agent is judged on a forecast only when it
    made one itself, and then with the lead's results counted as before."""
    if depth == 0:
        return history
    own = [h for h in history if not (isinstance(h, dict) and h.get("seeded"))]
    return history if any(contracts._forecast_record(h) is not None for h in own) else own


TURN_AGENT = re.compile(r"t(\d{1,4})\.(a\d{1,3})")   # an agent of an earlier notebook turn: t<turn seq>.<agent id>


def earlier_turn_report(store: Any, mission_id: str, ref: str) -> dict | str | None:
    """The stored report of an agent from an earlier turn of this mission's notebook (Mission 17, 2b.4: each turn is its own
    mission, so ``resume`` could only reach agents of the same turn, unlike Claude Code's resume of an agent by id). Read
    from that agent's own session transcript, its newest ``report`` event, which holds its whole history. The earlier
    turn has finished, so the read is stable on replay. A string is the error to show the planner."""
    m = TURN_AGENT.fullmatch(ref)
    if m is None:
        return None
    seq, agent_id = int(m.group(1)), m.group(2)
    from prophet_agent.tools.context_tool import mission_notebook
    db = getattr(store, "_store", store)
    nb = mission_notebook(store, mission_id)
    if not nb:
        return f"{ref} names an earlier turn, but this mission is not part of a notebook; resume an agent of this turn (a1)"
    with db.lock:
        row = db.conn.execute("SELECT id FROM missions WHERE notebook_id=? AND seq=? AND dropped_by IS NULL AND id<>?",
                              (nb, seq, mission_id)).fetchone()
        if row is None:
            return f"there is no earlier turn {seq} in this notebook to resume {ref} from"
        event = db.conn.execute("SELECT payload_json FROM child_agent_events WHERE mission_id=? AND agent_id=? AND kind='report' "
                                "ORDER BY seq DESC LIMIT 1", (row["id"], agent_id)).fetchone()
    if event is None:
        return f"turn {seq} has no sub-agent {agent_id} with a finished report to resume"
    report = json.loads(event["payload_json"])
    return report if isinstance(report, dict) else None


def _tools_in_brief(spec: dict, tools: dict[str, Tool]) -> list[str]:
    """The mission's tools the brief itself names. RETAIL (2026-12-23): four briefs said "run backtest_series … then forecast_report" and
    set no type, so they went to researchers without either, who wrote a forecast by hand that no check could read."""
    words = set(re.findall(r"[a-z0-9]+(?:_[a-z0-9]+)+", " ".join(str(spec.get(k) or "") for k in ("task", "deliverable"))))
    return [n for n in tools if n in words]


def _one_agent(ctx: Ctx, brain: Any, spec: dict, number: int, tools: dict[str, Tool], cfg: GoalConfig, context: str,
               history: list[dict], lane: dict | None = None) -> dict:
    """Runs one sub-agent with its own history, memo, notes and a tool list scoped by its type. ``lane`` (from
    runtime/lanes.py) makes it a research lane: it gets the board, shares identical web calls with the other lanes, reads its
    board messages before each step and cannot ask the person."""
    agent = agents.get(spec.get("agent_type")) or agents.TYPES["general"]
    prior = None
    earlier = False                     # continued from an earlier turn of the notebook, under a new id in this turn
    if spec.get("resume"):
        prior = next((h for h in reversed(history) if h.get("kind") == "subagent" and h.get("agent_id") == spec["resume"]), None)
        if prior is None and TURN_AGENT.fullmatch(str(spec["resume"])):
            prior = earlier_turn_report(ctx.store, ctx.mission_id, str(spec["resume"]))
            if isinstance(prior, str):
                return {"kind": "delegate", "error": prior}
            earlier = True
        if prior is None:
            return {"kind": "delegate", "error": f"no earlier sub-agent {spec['resume']!r} to resume; known: "
                    + (", ".join(sorted({h['agent_id'] for h in history if h.get('kind') == 'subagent' and h.get('agent_id')})) or "none")
                    + ". resume must be an exact existing agent ID. For new work, omit resume or set it to an empty string; "
                      "put a readable label in name instead."}
    # Mission 17 (audit of /agents): a resumed agent keeps its own id, session and transcript, as Claude Code, OpenCode and
    # Codex continue a child by its id. Before, every resume minted a new id and left the named session "completed".
    agent_id = prior["agent_id"] if prior and not earlier else f"a{number}"
    # Which run of this agent this is (0 for a new one): suffixes its transcript keys so a resumed run never reuses them.
    run_no = sum(1 for h in history if h.get("kind") == "subagent" and h.get("agent_id") == agent_id)
    sfx = f"@{run_no}" if run_no else ""
    sub_tools = agents.allowed(agent, tools)
    # The brief's tool list is the lead's decision and is read from the mission's tools, not only the type's: live AURATE
    # (round 20261128-063203) sent twenty analyst lanes to download and test drivers, and each reported "download_open_data
    # is not available" because the analyst type has no download tools.
    asked = [n for n in (spec.get("tools") or []) if isinstance(n, str) and n in tools and n not in ("notes", "board")]
    asked += [n for n in _tools_in_brief(spec, tools) if n not in asked]
    if asked:
        # The named tools are added to the type's own. They used to replace them, so a lead that named one tool left a researcher
        # without search: a dozen calls refused as unknown tools in seven missions (2026-12-22).
        sub_tools = {**sub_tools, **{n: tools[n] for n in asked}}
    elif agent.tools != ("*",) and not sub_tools:
        # Mission 17 (audit): a type whose tools exist only with a data context (verifier, data scientist) ran with none
        # and could only report that nothing was available. Refused here, with the fix, before any step is spent.
        return {"kind": "delegate", "error": f"agent_type {agent.name} has none of its tools in this mission (it uses "
                f"{', '.join(agent.tools)}). Pick another agent_type, or name the tools it needs in tools."}
    sub_tools.pop("notes", None)
    sub_tools["notes"] = _notes_for(ctx, agent_id)
    sub_tools["context_files"] = _context_for(ctx, agent_id)
    if lane:
        sub_tools = lanes.shared_tools(ctx, sub_tools)
        sub_tools["board"] = lanes.board_tool(ctx, agent_id, lane["roster"])
    # The step budget is the type's own (AgentType.steps). It was declared but never read (audit item 24), so every sub-agent
    # got cfg.sub_steps whatever its type said.
    sub_cfg = GoalConfig(max_iterations=agent.steps, stall_window=cfg.stall_window, depth=1, sub_steps=cfg.sub_steps,
                         tag=f"d1.{agent_id}", lane=agent_id if lane else "", collaboration=cfg.collaboration,
                         agent_scope=agent_id,
                         done_when=tuple(c["text"] for c in a2a.criteria(spec)),
                         earlier_runs=tuple((run, tuple(sorted(paths))) for run, paths in _runs_with_outputs(history)))
    # Live (Beijing 3c379255, 2026-11-23): four analysts started with an empty history and each ran the lead's inspect_data
    # again, then read the same pages, and the step stalled. They start with the lead's tool results so far, so an identical
    # call is answered with the earlier result, as it is for the lead.
    sub_history: list[dict] = list(prior.get("evidence") or []) if prior else seed_history(history)
    seeded_len = len(sub_history)
    sub_tools = _sub_observation_tools(sub_tools, sub_history)
    goal = _child_brief(spec, agent, agent_id, prior is not None, history, cfg, lane.get("siblings") if lane else None)
    if lane:
        goal += "\n\n" + lane["brief"]
    from prophet_agent.runtime.agent_sessions import AgentSessions
    sessions = AgentSessions(ctx.store)
    try:
        existing = sessions.get(ctx.mission_id, agent_id)
    except KeyError:
        existing = None
    if prior is not None and existing is not None:
        sessions.resume(ctx.mission_id, agent_id, goal, idem_key=f"resume:{ctx.step_idx}")
    else:
        sessions.create(ctx.mission_id, agent_id, parent_agent_id="main", mode="lane" if lane else "delegate",
                        agent_type=agent.name, brief=goal)
        session = sessions.get(ctx.mission_id, agent_id)
        if session["status"] in ("created", "checkpoint", "partial"):
            sessions.transition(ctx.mission_id, agent_id, "running")
    if cfg.collaboration:
        sub_tools["agent_messages"] = _messages_for(ctx, agent_id)
    label = names.for_task(spec.get("task"), spec.get("name"), fallback=f"{agent.name.capitalize()} {number}")
    _agent_started(ctx, agent_id, agent.name, {**spec, "name": label}, bool(lane))
    play = agents.playbooks(agent)
    sub_context = (context + "\n\n" if context else "") + (play[:7000] if play else "")
    # Sub-agent steps are top-level steps of the same ledger, numbered in call order like any others, so a resumed run
    # replays them. They are not wrapped in an outer ctx.step, which would nest their numbers inside one another.
    # Round 3 (A5-01): the sub-agent's calls run on the delegated lane, so they draw on its own grant, not the lead's.
    prev_lane, ctx.lane = ctx.lane, "delegated"
    previous_step = ctx.on_step
    ctx.on_step = lambda idx, name, value: sessions.append(ctx.mission_id, agent_id, "step",
        {"index": idx, "name": name, "value": value}, idem_key=f"step:{idx}")
    budget_stop: BudgetExceeded | None = None
    child_memory = Memo() if cfg.collaboration else None
    try:
        try:
            sub = _run(ctx, brain, goal, sub_tools, sub_cfg, sub_context.strip(), sub_history, child_memory)
        except BudgetExceeded as exc:
            # Gold round 20261204-045512: lane a7 read a Goldman forecast page (the lead cited "$4,800 for 2027" from the board),
            # then reached its own call allowance. The lane's handler stored an empty report with no evidence, so the figure no
            # tool had printed, as far as the mission knew, failed the answer as unverified. A lane that stops on its own
            # allowance keeps what it read: only the mission's own time (a checkpoint the person continues) still propagates.
            if not lane or exc.which == "max_seconds":
                raise
            budget_stop = exc
            sub = {"status": "budget", "reason": f"the lane reached its {exc.which} allowance"}
        part = 1
        segment_cap = cfg.child_segments if cfg.collaboration else SUB_CONTINUES
        while segment_cap is None or part <= segment_cap:
            if budget_stop is not None:
                break
            # Claude Code resumes a sub-agent with its own transcript; here a sub-agent whose step allowance ran out while it
            # was still finding things gets another part of its own loop, with its history kept. The decision is read from
            # the stored history, and the part starts at the next step index, so a resumed run replays both parts in order.
            stalled = bool(sub.get("stalled"))
            if (sub.get("status") != "checkpoint" and not stalled) or _own_progress(sub_history[seeded_len:]) < SUB_PROGRESS_CALLS:
                break
            sessions.checkpoint(ctx.mission_id, agent_id, {"step_index": ctx.step_idx, "segment": part - 1},
                                memo=child_memory.text if child_memory is not None else None,
                                idem_key=f"segment:{part - 1}{sfx}")
            sub_history.append({"kind": "continued", "note": _stall_resume_note(sub_history) if stalled else SUB_CONTINUE_NOTE})
            seeded_len = len(sub_history)
            sub = _run(ctx, brain, goal, sub_tools, replace(sub_cfg, segment=part, start=part * sub_cfg.max_iterations),
                       sub_context.strip(), sub_history, child_memory)
            part += 1
    except (BudgetExceeded, Paused):
        sessions.transition(ctx.mission_id, agent_id, "checkpoint")
        raise
    except OutcomeUnknown:
        sessions.transition(ctx.mission_id, agent_id, "outcome_unknown")
        raise
    except Cancelled:
        sessions.transition(ctx.mission_id, agent_id, "cancelled")
        raise
    except LeaseLost:
        raise
    except Exception as exc:
        if sessions.get(ctx.mission_id, agent_id)["status"] == "running":
            sessions.transition(ctx.mission_id, agent_id, "failed", reason=redact(type(exc).__name__))
        raise
    finally:
        ctx.lane = prev_lane
        ctx.on_step = previous_step
    answer = sub.get("answer", "") or sub.get("draft", "")
    status, reason = sub.get("status"), sub.get("reason", "")
    if not str(answer).strip():
        # Round 3, A5-05: live, an analyst that wrote no answer was reported as "partial" with its run status, and the lead read
        # the empty report as work done. No written answer is not met, whatever the run status says. The lead still gets
        # what the sub-agent read (partial_report), as Claude Code hands back a sub-agent's partial output at its turn limit.
        status, reason = "not_met", "the sub-agent gave no written answer" + (f": {reason}" if reason else "")
        answer = partial_report(sub_history, "it ran out of steps before writing a report" if sub.get("status") == "checkpoint"
                                else "it ended without writing a report", sub.get("reason", ""), sub.get("draft", ""))
        if _own_progress(sub_history) > 0:
            status = "partial"      # it did work the lead can use; "not met" is kept for a sub-agent that found nothing
    if budget_stop is not None:
        status = "budget"                # the lane's own words: it stopped on an allowance, and the lead reads what it had read
    task = str(spec["task"]).strip()
    # A sub-agent's figures are checked against the tool results it saw, never against its brief: the task is the lead
    # agent's own words, so a figure repeated from it would pass without any tool having printed it (audit item 3).
    obs = {"kind": "subagent", "agent_id": agent_id, "name": label, "agent_type": agent.name, "task": task,
           "tools": sorted(sub_tools), "status": status, "answer": answer, "reason": reason,
           "steps": len(sub_history), "files": _files_of(sub_history), "evidence": sub_history,
           "findings": [str(f)[:300] for f in sub.get("findings") or []][:12],
           "figures": [{**lanes.figure_fields(f), "name": str(f["name"])[:120], "value": str(f["value"])[:60],
                        "sourced": not unverified(str(f["value"]), sub_history, "")}
                       for f in sub.get("figures") or [] if isinstance(f, dict) and "name" in f and "value" in f][:20]}
    if lanes.contrary_of(sub):
        obs["contrary"] = lanes.contrary_of(sub)
    if sub.get("limits"):
        obs["limits"] = str(sub["limits"])[:400]     # met with limits: what the lane tried and could not establish
    # Mission 17: the structured report (runtime/a2a.py). Criteria marks are kept only where this agent's own steps show them.
    checked = a2a.check_criteria(spec, sub.get("criteria"), sub_history, run_status=status,
                                  unsourced=bool(answer and (unverified(answer, sub_history, "") or any(not f["sourced"] for f in obs["figures"]))))
    own = [h for h in sub_history if isinstance(h, dict) and h.get("kind") == "tool" and not h.get("seeded")]
    obs["report"] = a2a.report(status, agent_id, checked, obs["files"],
                               {"steps": len(sub_history), "own_calls": sum(1 for h in own if "repeat_of" not in h),
                                "successful_calls": _own_progress(sub_history), "repeats": sum(1 for h in own if "repeat_of" in h)})
    # A4-14: the sub-agent's own figure list is reconciled too. A figure it marked unsourced reaches the lead even when the
    # answer text leaves it out, so the lead never reads an unsourced figure as checked.
    bad = unverified(answer, sub_history, "") if answer else []
    bad = list(dict.fromkeys(bad + [f["value"] for f in obs["figures"] if not f["sourced"]]))
    if bad:
        obs["unverified"] = bad          # the lead agent is told which of the report's figures no tool printed
    # Mission 9 (task 1): each claim the report lists (value, source and quote) is checked against the page text the research cache
    # holds for its source. The check is a ledger step, so a resumed run reads the stored statuses and never reads the cache again.
    if claim_checks.parse_claims(answer):
        checked = ctx.step(f"claims:{agent_id}", lambda _c: claim_checks.check_report_claims(answer, sub_history))
        obs["claims"], obs["claim_summary"] = checked["claims"], checked["summary"]
    _leave_out_rejected(obs, bad)
    obs["answer"] = str(obs.get("answer") or "") + _never_succeeded(sub_history) + _asked_not_made(task, [*history, *sub_history])
    sessions.append(ctx.mission_id, agent_id, "report", obs, idem_key=f"report{sfx}")
    current = sessions.get(ctx.mission_id, agent_id)["status"]
    if current == "running":
        sessions.checkpoint(ctx.mission_id, agent_id, {"step_index": ctx.step_idx, "status": status},
                            memo=child_memory.text if child_memory is not None else None,
                            idem_key=f"final-checkpoint{sfx}")
        sessions.transition(ctx.mission_id, agent_id, "completed" if status == "met" else "partial")
    return obs


def _delegate(ctx: Ctx, brain: Any, plan: dict, tools: dict[str, Tool], cfg: GoalConfig, context: str,
              history: list[dict]) -> list[dict]:
    """Runs one or several sub-agents (in parallel when several) and returns an observation for each. Only a sub-agent's
    report returns to the parent; its working stays in its own history."""
    if cfg.depth > 0:
        return [{"kind": "delegate", "error": "a sub-agent cannot start another sub-agent; do the step yourself"}]
    specs = [sp for sp in _specs(plan) if str(sp.get("task") or "").strip()]
    if not specs:
        return [{"kind": "delegate", "error": "a delegated task needs a task description"}]
    started = sum(1 for h in history if h.get("kind") == "subagent")       # numbers new ids; resumes keep theirs
    unknown = [sp.get("agent_type") for sp in specs if sp.get("agent_type") and agents.get(sp["agent_type"]) is None]
    if unknown:
        return [{"kind": "delegate", "error": f"unknown agent_type {unknown}; types: {', '.join(agents.TYPES)}"}]
    if cfg.collaboration:
        # Persist the complete roster before any worker starts, including workers that may crash before their first plan.
        from prophet_agent.runtime.agent_sessions import AgentSessions
        sessions = AgentSessions(ctx.store)
        for k, spec in enumerate(specs):
            if spec.get("resume"):
                continue                 # an existing agent keeps its session; _one_agent records the resume
            ident = f"a{started + 1 + k}"
            role = agents.get(spec.get("agent_type")) or agents.TYPES["general"]
            sessions.create(ctx.mission_id, ident, parent_agent_id="main", mode="delegate", agent_type=role.name,
                            brief=_child_brief(spec, role, ident, False, history, cfg))
    if len(specs) == 1:
        return [_one_agent(ctx, brain, specs[0], started + 1, tools, cfg, context, history)]

    from concurrent.futures import ThreadPoolExecutor

    from prophet_agent.usage import carry_run
    base = (ctx.step_idx + 2) * BRANCH_BLOCK
    results: list[Any] = [None] * len(specs)
    failures: list[BaseException | None] = [None] * len(specs)

    def work(k: int) -> None:
        try:
            branch = ctx.branch(base + k * BRANCH_STRIDE)
            results[k] = _one_agent(branch, brain, specs[k], started + 1 + k, tools, cfg, context, history)
        except BaseException as exc:      # re-raised below, on the calling thread, once the others have settled
            failures[k] = exc

    with ThreadPoolExecutor(max_workers=len(specs)) as pool:
        list(pool.map(carry_run(work), range(len(specs))))
    # A question for the person, a cancel or a spent budget in any branch stops the whole step, the way it would inline.
    for kind in (Paused, Cancelled, OutcomeUnknown, BudgetExceeded):
        for exc in failures:
            if isinstance(exc, kind):
                raise exc
    for exc in failures:
        if exc is not None:
            raise exc
    return results


def _horizon_unit(text: str) -> str:
    """The unit a horizon phrase names, as one of the keys of HORIZON_LABELS."""
    t = text.lower()
    if t.startswith(("trading", "business")):
        return "trading_day"
    if t.startswith(("period", "step")):
        return "period"
    for unit in ("day", "week", "month", "quarter", "year"):
        if t.startswith(unit):
            return unit
    return "period"


def requested_horizon(goal: str) -> tuple[int, str] | None:
    """The horizon the goal asks for, as (count, unit), or None when it states none or states more than one.

    Motivation vs Logic
    Motivation: "next 20 trading days" is the span the person wants a forecast over. A plan that forecasts 14 steps answers
    a different question, and nothing compared the two (audit item 10, 2026-11-22).
    Logic: read the phrasings people use with digits ("next N unit", "N unit ahead", "horizon of N unit"). Word numbers are
    not read. Two different horizons in one goal are ambiguous, so none is returned and no comparison is made: that is a
    decision for the person, not a guess.
    """
    found = set()
    for m in HORIZON_REQUEST.finditer(goal or ""):
        found.add((int(m.group(1) or m.group(3)), _horizon_unit(m.group(2) or m.group(4))))
    if not found:
        # Round 21 (GOLD): "over the next year" has no digit, so no horizon was read and a forecast that ended in 2018 passed.
        # One unit is read only after over, for, during or within, so "rates next year" (a calendar year) is not taken.
        for m in ONE_UNIT_REQUEST.finditer(goal or ""):
            found.add((1, _horizon_unit(m.group(1))))
    if len(found) != 1:
        return None
    count, unit = next(iter(found))
    return (count, unit) if count >= 1 else None


def _plan_horizon(history: list[dict]) -> tuple[int, dict] | None:
    """The horizon of the forecast that stands (the newest single-series one) and its record. None when no such forecast
    has run. A panel pack is skipped: it holds several series and has no horizon of its own.

    Motivation vs Logic
    Motivation: the check must read the horizon the plan actually used, which is the one TimesFM was given, not the one the
    planner says it meant to use.
    Logic: the record's configuration holds the horizon TimesFM ran; if a record does not carry it, the call's own argument
    is the next source.
    """
    latest = None
    for h in history:
        rec = contracts._forecast_record(h) if isinstance(h, dict) else None
        if rec is not None and not rec.get("panel"):
            latest = (h, rec)
    if latest is None:
        return None
    h, rec = latest
    cfg = rec.get("config") if isinstance(rec.get("config"), dict) else {}
    horizon = cfg.get("horizon")
    if not (isinstance(horizon, int) and not isinstance(horizon, bool)):
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        horizon = args.get("horizon")
    if not (isinstance(horizon, int) and not isinstance(horizon, bool)) or horizon < 1:
        return None
    return horizon, rec


def _series_step(rec: dict) -> tuple[float, bool] | None:
    """The series step in days, and whether it is a calendar step (monthly, quarterly, yearly). None when the forecast record
    does not state a usable step.

    Motivation vs Logic
    Motivation: "6 weeks" is 6 periods of a weekly series and 42 of a daily one. Without the step the request cannot be turned
    into the periods the forecast runs in.
    Logic: accept a step name ("weekly"), the profile's own text ("7 days 00:00:00") or a number of days. Anything else is
    no step at all, so the caller reports the comparison as not made rather than guessing one.
    """
    cfg = rec.get("config") if isinstance(rec.get("config"), dict) else {}
    step = cfg.get("series_step", rec.get("series_step"))
    if isinstance(step, bool):
        return None
    if isinstance(step, (int, float)):
        return _calendar_step(float(step)) if 0 < step < 1e6 else None
    if not isinstance(step, str):
        return None
    text = step.strip().lower()
    if text in SERIES_STEPS:
        return SERIES_STEPS[text], text in CALENDAR_STEPS
    m = STEP_TEXT.fullmatch(text)
    if m and 0 < float(m.group(1)) < 1e6:
        return _calendar_step(float(m.group(1)))
    return None


def _calendar_step(days: float) -> tuple[float, bool]:
    """A typical step in days, read as a calendar month, quarter or year when it is one. Round 21 (AURATE, 2026-11-27): month-end
    dates gave a typical step of 31 days, so five years read as 58.9 periods against the 60 the forecast ran, the finish was
    blocked again and again, and the run stalled."""
    for low, high, name in ((28, 31, "monthly"), (89, 92, "quarterly"), (365, 366, "yearly")):
        if low <= days <= high:
            return SERIES_STEPS[name], True
    return days, False


MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december")
NAMED_MONTH = re.compile(r"\b(?:all of|for|in|during|through|over|the month of|until|to the end of)\s+(" + "|".join(MONTHS)
                         + r")(?:\s+(\d{4}))?\b", re.I)
NEXT_MONTH = re.compile(r"\bnext (?:calendar )?month\b", re.I)
WINDOW_SLACK_DAYS = 4      # a trading-day series has no weekend or holiday rows, so its last date can fall a few days short


def _month_end(year: int, month: int):
    import calendar
    import datetime as dt
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def requested_window(goal: str, history: list[dict]) -> tuple[str, Any] | None:
    """The calendar month the person asked about, as (label, last date), read from the goal and from their answers to
    questions. "Next month" is the month after the data's last date; a named month is the next one that ends after it.
    None when no such month is named, or the data's last date is unknown.

    Live wti_budget (2026-11-23): asked for "next month", the person answered "All of December 2026"; the plan forecast 21
    trading days from 18 November, which end on 16 December, and the answer said the second half was not forecast."""
    import datetime as dt
    end = _data_facts(history).get("data_end")
    if not end:
        return None
    last = dt.date.fromisoformat(end)
    from .grounding import _as_text
    texts = [goal or ""] + [_as_text(h.get("answers")) for h in history
                            if h.get("kind") in ("ask_user", "evaluator_question") and h.get("answers")]
    found = None
    for text in texts:                                   # the person's answer, given later, wins over the goal's words
        for m in NAMED_MONTH.finditer(text):
            month = MONTHS.index(m.group(1).lower()) + 1
            year = int(m.group(2)) if m.group(2) else last.year
            if not m.group(2) and _month_end(year, month) <= last:
                year += 1
            if _month_end(year, month) > last:
                found = (f"{m.group(1).capitalize()} {year}", _month_end(year, month))
        if NEXT_MONTH.search(text) and found is None:
            y, mo = (last.year + 1, 1) if last.month == 12 else (last.year, last.month + 1)
            found = (f"next month ({MONTHS[mo - 1].capitalize()} {y})", _month_end(y, mo))
    return found


def _forecast_last_date(history: list[dict]):
    """The date of the last forecast step in the newest pack's table, or None when it has no dates."""
    import datetime as dt
    for h in reversed(history):
        res = contracts._ok_result(h, "forecast_report") if isinstance(h, dict) else None
        rows = ((res or {}).get("table") or {}).get("rows") if isinstance(res, dict) else None
        if rows:
            try:
                return dt.date.fromisoformat(str(rows[-1]["date"])[:10])
            except (KeyError, TypeError, ValueError):
                return None
    return None


def window_checks(goal: str, history: list[dict]) -> list[dict]:
    """The pack reaches the end of the calendar month the person asked about. A block: the plan must forecast that far."""
    window = requested_window(goal, history)
    last = _forecast_last_date(history)
    if window is None or last is None:
        return []
    label, end = window
    import datetime as dt
    ok = last >= end - dt.timedelta(days=WINDOW_SLACK_DAYS)
    detail = f"the request covers {label}, which ends {end.isoformat()}; the forecast's last date is {last.isoformat()}"
    if not ok:
        detail += (". Forecast through the end of that month (count the steps from the data's last date), then report the "
                   "figures for that month's dates only")
    return [contracts._check("window_matches_request", ok, detail, "block")]


def _stored_health_verdict(history: list[dict]) -> str | None:
    """The health verdict on the pack the person receives, or None when no forecast stored one.

    A later timesfm_forecast is a diagnostic. It does not replace the newest forecast_report.
    """
    return contracts.delivered_verdict(history)


def _dated_span_check(asked: str, count: int, unit: str, rec: dict, history: list[dict]) -> dict | None:
    """The horizon check by calendar dates, for a request in days, weeks, months, quarters or years when the forecast's window
    names its first and last dates. None when the request is in periods or trading days, or the window has no dates.

    Motivation: panel round 4 (NVDA, 2026-11-27), "the next 2 months" on a trading-day series ran 40 steps from 27 November
    2026 to 26 January 2027, two calendar months, but the period count read 2 x 30.4 = 60.9 daily periods and blocked the
    finish; the evaluator repeated the wrong figure and the run stalled. Logic: the span runs from the data's last date (or
    the day before the first forecast date) to the last forecast date, and must match the requested days within 5 % or 4
    days, whichever is larger, which covers weekends and holidays at either end.
    """
    import datetime as dt
    # Round 6 (CO2): "the next 30 days" on a daily series kept on a business-day index ran 30 steps over 42 calendar days
    # and was blocked, and the loop wandered between 22 and 26 steps. A request in days counts daily values, as before.
    if unit in ("period", "trading_day", "day"):
        return None
    window = rec.get("window") if isinstance(rec.get("window"), dict) else None
    if window is None:
        return None
    try:
        first = dt.date.fromisoformat(str(window.get("first"))[:10])
        last = dt.date.fromisoformat(str(window.get("last"))[:10])
    except ValueError:
        return None
    # Only a series stepped in days or weeks. A monthly point is dated at its period's start, so six months from November
    # end on 1 April, 152 days on (panel round 5, CPI: the check asked for 7, then 8 months). The period count is exact there.
    step = _series_step(rec)
    steps = window.get("steps")
    gap = ((last - first).days / (steps - 1)) if isinstance(steps, int) and steps > 1 else None
    # Weekly too (round 6, NGSTORAGE: 8 weekly steps were read as 50 days against 56 and blocked). Only a series stepped in
    # single days, where trading days and calendar days part, is checked by its dates.
    if (step is not None and (step[1] or step[0] >= 2)) or (gap is not None and gap >= 2):
        return None
    end = _data_facts(history).get("data_end")
    try:
        start = dt.date.fromisoformat(str(end)[:10]) if end else first - dt.timedelta(days=1)
    except ValueError:
        start = first - dt.timedelta(days=1)
    if start >= first:
        start = first - dt.timedelta(days=1)
    wanted = count * UNIT_DAYS[unit]
    span = (last - start).days
    ok = abs(span - wanted) <= max(4.0, 0.05 * wanted)
    detail = (f"{asked}, about {wanted:.0f} calendar days; the forecast runs from {first.isoformat()} to {last.isoformat()}, "
              f"{span} days after the data's last date")
    if not ok:
        detail += ", so the plan must forecast the requested span"
    return contracts._check("horizon_matches_request", ok, detail, "block")


def horizon_checks(goal: str, history: list[dict], today: str | None = None) -> list[dict]:
    """The check that the forecast that stands runs over the horizon the goal asks for. Empty when the goal states no horizon
    or no forecast has run: the check is left out, not reported as passing.

    Motivation vs Logic
    Motivation: before this, a plan of 14 steps for a request of 20 trading days could finish as "met", because no check put
    the plan's horizon beside the requested one. The mismatch has to be visible and has to be answered.
    Logic: a request in periods must equal the forecast's horizon. A calendar request is converted with the series step, and a
    daily series reads one period per trading day. A mismatch is a block: the finish is refused and the planner must forecast
    the requested span. A calendar request with no recorded step cannot be converted; that is a warning the answer carries,
    not a block, so every calendar forecast is not refused for a field the record does not yet hold.
    "The next N units" runs from today (the run's stored date), not from the data's last date. Round 21 (VNUNEMP and AURATE,
    2026-11-27): series ending in 2024 were forecast for 2 and 5 years from their last point, so most of each forecast lay in
    the past and the check passed. When the data ends more than one step before today, the periods between them are added to
    the request.
    """
    plan = _plan_horizon(history)
    # Mission BTC (2026-12-22): "where is Bitcoin likely to be in 3 months" is not a phrasing requested_horizon reads, so the age
    # of the data was never checked, and a forecast to June 2024 was accepted three times in December 2026. How old the data is
    # does not depend on how the question is worded, so it is checked for every forecast.
    stale = _stale_data_check(history, today, step, plan[1]) if plan and (step := _step_days(plan[1])) else None
    checks_before: list[dict] = [stale] if stale else []
    window = window_checks(goal, history)
    request = requested_horizon(goal)
    if window:
        return checks_before + window          # a calendar month asked for by name is the span; "next month" counted in days is not
    if request is None or plan is None:
        return checks_before
    count, unit = request
    horizon, rec = plan
    label = HORIZON_LABELS[unit] if count != 1 else HORIZON_LABELS[unit].rstrip("s")
    asked = f"the request asks for {count} {label}"
    if (dated := _dated_span_check(asked, count, unit, rec, history)) is not None:
        return checks_before + [dated]
    if unit == "period":
        expected, slack = float(count), 0.5
    else:
        step = _series_step(rec)
        if step is None:
            return checks_before + [contracts._check("horizon_matches_request", False,
                                     f"{asked}, but the series step is not recorded, so the request cannot be converted into "
                                     f"periods; the forecast runs {horizon} periods", "warn")]
        step_days, calendar = step
        if unit == "trading_day" and step_days == 1.0:
            expected = float(count)
        else:
            expected = count * UNIT_DAYS[unit] / step_days
        # A calendar step lines up with the calendar; a fixed-length step cannot, since month lengths vary by a day or two.
        slack = 0.5 if calendar or unit not in ("month", "quarter", "year") else 1.0
        if (gap := _periods_before_today(history, today, step_days, rec)) is not None:
            expected += gap[0]
            asked += (f" from today ({today}); the data ends {gap[1]}, {gap[0]} periods earlier, so the forecast must also "
                      "cover those periods")
    ok = abs(expected - horizon) <= slack
    detail = f"{asked}, which is {expected:.1f} periods at the series step; the forecast runs {horizon} periods"
    if not ok:
        detail += ", so the plan must forecast the requested span"
    return checks_before + [contracts._check("horizon_matches_request", ok, detail, "block")]


def _step_days(rec: dict) -> float | None:
    """The days between two points of the forecast that stands: its recorded step, else the spacing of its own future dates."""
    import datetime as dt
    if (step := _series_step(rec)) is not None:
        return step[0]
    try:
        days = [dt.date.fromisoformat(str(d)[:10]) for d in (rec.get("future_dates") or [])]
    except ValueError:
        return None
    return (days[-1] - days[0]).days / (len(days) - 1) if len(days) > 1 and days[-1] > days[0] else None


def _forecast_from(plan: dict, today: str | None) -> str | None:
    """The date a forecast must reach forward from: today for a question about the world. None when the research plan says the
    person's own files are enough: what comes next in their file follows the file's last row, however old it is."""
    return None if plan and plan.get("outside_research") is False else today


def _series_end(history: list[dict], rec: dict | None, step_days: float) -> str | None:
    """The last observed date of the series the standing forecast was made from: the record's own last_observed date, else
    one step before its first forecast date, else the newest time column the files were inspected with."""
    import datetime as dt
    rec = rec if isinstance(rec, dict) else {}
    last = rec.get("last_observed")
    if isinstance(last, dict) and re.match(r"\d{4}-\d{2}-\d{2}", str(last.get("date") or "")):
        return str(last["date"])[:10]
    first = (rec.get("window") or {}).get("first") if isinstance(rec.get("window"), dict) else None
    first = first or (rec.get("future_dates") or [None])[0]
    if first and re.match(r"\d{4}-\d{2}-\d{2}", str(first)):
        try:
            return (dt.date.fromisoformat(str(first)[:10]) - dt.timedelta(days=round(step_days))).isoformat()
        except ValueError:
            pass
    return _data_facts(history).get("data_end")


def _stale_data_check(history: list[dict], today: str | None, step_days: float, rec: dict | None = None) -> dict | None:
    """A block when the series the forecast stands on ends long before today, None when it is current or a date is missing.

    Motivation: round 21 (2026-11-27), GOLD forecast October 2017 to September 2018 from a stopped series and was judged
    met; VNUNEMP and AURATE forecast from 2024 data while their own research had 2025 and 2026 figures. A forecast "from
    now" needs data that reaches close to now.
    Logic: the allowed age is how long a fresh release normally takes at the series step (150 days for monthly, 270 for
    quarterly, 640 for yearly, 30 for shorter steps). Older data blocks the finish with what to do instead."""
    import datetime as dt
    end = _series_end(history, rec, step_days)
    if not today or not end:
        return None
    try:
        days = (dt.date.fromisoformat(str(today)[:10]) - dt.date.fromisoformat(str(end)[:10])).days
    except ValueError:
        return None
    kind = "yearly" if step_days >= 360 else "quarterly" if step_days >= 85 else "monthly" if step_days >= 27 else "short"
    if days <= CURRENT_DATA_DAYS[kind]:
        return None
    return contracts._check(
        "data_is_current", False,
        f"the data ends {str(end)[:10]}, {days} days before today ({str(today)[:10]}); a {kind} series is normally published "
        f"within {CURRENT_DATA_DAYS[kind]} days. A series that stops has often been ended and replaced: read its publisher's page or "
        "catalogue for what took its place, whatever name or number you started from. Otherwise fetch the series from a source that has the recent figures (the provider's "
        "own service, FRED, or the figures research found, added to the series with their sources), forecast from there, "
        "and if no newer figure exists, say in the answer how old the data is", "block")


def _periods_before_today(history: list[dict], today: str | None, step_days: float,
                          rec: dict | None = None) -> tuple[int, str] | None:
    """Whole periods between the data's last date and today, with that date, when the data ends more than one and a half
    steps before today (a monthly figure for last month is on time). None otherwise, or when a date is missing."""
    import datetime as dt
    end = _series_end(history, rec, step_days)
    if not today or not end or step_days < 1:
        return None
    try:
        last = dt.date.fromisoformat(str(end)[:10])
        now = dt.date.fromisoformat(str(today)[:10])
    except ValueError:
        return None
    mps = calendar_months_per_step(step_days)
    if mps is not None:
        # Round 20261129-185831 (AUUNEMP, GOLD): a monthly point is dated at its month's start, so October's figure read on
        # 29 November was 59 days old, more than one and a half steps, and a month was added: 25 steps for "the next 24
        # months" and 13 for "the next year". The evaluator read November 2026 to October 2028 and refused both packs. A
        # calendar step counts the whole periods between the last observed one and the current one, whatever day either
        # is dated on; the current period is the first of the span asked for.
        gap = (now.year * 12 + now.month - 1) // mps - (last.year * 12 + last.month - 1) // mps - 1
        return (gap, last.isoformat()) if gap >= 1 else None
    days = (now - last).days
    if days <= 1.5 * step_days:
        return None
    return int(days // step_days), last.isoformat()


def calendar_months_per_step(step_days: float) -> int | None:
    """1 for a monthly step, 3 for a quarterly one, 12 for a yearly one, None for any other step."""
    return 1 if 27 <= step_days <= 31.5 else 3 if 85 <= step_days <= 93 else 12 if 360 <= step_days <= 367 else None


def horizon_note(goal: str, history: list[dict], today: str | None = None, for_person: bool = False) -> str | None:
    """The failing horizon checks in one sentence, or None when every check holds or none applies. ``for_person`` leaves out a check
    that could not be made: "the series step is not recorded" tells the reader of a house price forecast nothing (2026-12-22)."""
    failing = [c for c in horizon_checks(goal, history, today) if not c["ok"] and (not for_person or c["severity"] == "block")]
    return ("Horizon check (computed): " + contracts.summarise(failing)) if failing else None


def _dated(context: str, today: str | None) -> str:
    """The context with the run's date at its head, so the planner, the evaluator and the composer all read it.

    Motivation vs Logic
    Motivation: live Nvidia mission (2026-11-26), the planner used data_end 2026-07-24 because nothing told it the date. A data end
    that is guessed is a wrong forecast window.
    Logic: the date is the one stored in the contracts step (the ledger), so a resumed run reads the same line. A run without a
    stored date (a mission started before this change) keeps its context unchanged.
    """
    if not today:
        return context
    # Panel round 20270102-011406 (EPL): the model still said the real date was 2025 and called downloaded data synthetic.
    line = (f"The date today is {today}. Any data end, latest date or current figure is on or before this day; do not "
            "assume a date later than it. A date on or before it is in the past, even if it is later than anything you "
            "remember: do not call downloaded data with such dates synthetic or simulated.")
    return line + ("\n\n" + context if context else "")


# Mission 16: tool names are snake_case of at most three words. A renamed tool keeps its old name here, so a stored plan, a
# replayed ledger or a model that learned the old name still reaches it.
TOOL_ALIASES = {"list_open_data_sources": "open_data_sources"}


# Batch 97: a tool a lane re-sends after a pivot is withdrawn for the rest of that lane's run. These stay available: they
# read results already in the evidence, or keep the lane's own notes and board.
WITHDRAW_EXEMPT = ("notes", "board", "read_observation", "context_files", "agent_messages", "load_tools")


def _research_plan(ctx: Ctx, brain: Any, goal: str, context: str, tools: dict[str, Tool], today: str | None) -> dict:
    """The stored research plan, or {} when the model gave none: the mission then runs without one."""
    def ask(_c: Ctx) -> dict:
        try:
            return research_plan.clean(brain.decide(research_plan.messages(goal, context, sorted(tools), today),
                                                    research_plan.SCHEMA, "research_plan"))
        except (BudgetExceeded, Cancelled, Paused, LeaseLost):
            raise
        except Exception as exc:                 # noqa: BLE001 - a plan helps; its absence must not end a mission
            log.warning("no research plan: %s", type(exc).__name__)
            return {}
    return ctx.step("research_plan", ask) or {}


def _wants_forecast(goal: str, plan: dict) -> bool:
    """The research plan says whether the question asks for future values; the words of the goal decide without one."""
    return plan["question_type"] == "forecast" if plan else bool(FORECAST_GOAL.search(goal))


def _wants_outside(goal: str, plan: dict) -> bool:
    return bool(plan.get("outside_research")) if plan else bool(EXTERNAL_GOAL.search(goal))


def _run(ctx: Ctx, brain: Any, goal: str, tools: dict[str, Tool], cfg: GoalConfig, context: str,
         history: list[dict], memory: Memo | None = None) -> dict:
    """The loop itself. Used for the goal and, recursively with depth 1, for a delegated sub-agent."""
    memo = memory if memory is not None else Memo()
    plan_of_record: dict = {}
    if cfg.depth > 0:
        # Batch 97: tools withdrawn by a pivot stay withdrawn in a resumed part or run. Read from the stored history,
        # so a replay makes the same decision; a copy, so the caller's tool dict is not changed.
        gone = {h.get("tool") for h in history if h.get("kind") == "withdrawn"}
        tools = {k: v for k, v in tools.items() if k not in gone}
    if cfg.depth == 0:
        tools = {**tools, "notes": _notes_for(ctx, "main"), "context_files": _context_for(ctx, "main"),
                 "read_observation": _observation_tool(history)}
        # Which instructions this mission ran under, recorded once so a resumed run reads it back unchanged.
        # The brief is stored with them: the goal, what counts as done, what must not change, and the budget. It is data a
        # resumed run and a reader can see, so a summary of the work can never drop it.
        def record(c: Ctx) -> dict:
            recorded = {n: {"version": prompts.current(n).version, "sha256": prompts.current(n).sha256}
                        for n in prompts.CURRENT}
            recorded["brief"] = {"goal": goal, "done_when": DONE_WHEN, "must_not_change": MUST_NOT_CHANGE,
                                 "budget": {"steps_per_part": cfg.max_iterations, "tool_calls": cfg.tool_budget}}
            # Mission 9 (M9-7): the date is read once and stored here, so a resumed run sees the same date the first run did.
            recorded["today"] = time.strftime("%Y-%m-%d")
            recorded["collaboration_version"] = 1
            if cfg.orchestrate:
                recorded["orchestrate"] = True
            if cfg.selections:
                recorded["capabilities"] = list(cfg.selections)
            if cfg.research_plan:
                recorded["research_plan"] = True        # a mission stored without it replays without the step
            if cfg.reader_review:
                recorded["reader_review"] = True
            recorded["cited_figures"] = True            # a mission stored without it keeps the check it was judged by
            return recorded
        stored = ctx.step("contracts", record)
        cfg = replace(cfg, collaboration=bool(isinstance(stored, dict) and stored.get("collaboration_version")))
        ctx.cited_figures = bool(isinstance(stored, dict) and stored.get("cited_figures"))
        cfg = replace(cfg, orchestrate=bool(isinstance(stored, dict) and stored.get("orchestrate")),
                      reader_review=bool(isinstance(stored, dict) and stored.get("reader_review")))
        if cfg.collaboration:
            from prophet_agent.runtime.agent_sessions import AgentSessions
            sessions = AgentSessions(ctx.store)
            lead = sessions.create(ctx.mission_id, "main", mode="lead", agent_type="orchestrator", brief=goal, status="running")
            if lead["status"] in ("checkpoint", "partial", "completed", "completed_with_gaps"):
                sessions.resume(ctx.mission_id, "main", goal, idem_key=f"reopen:{ctx.step_idx}")   # a later part reopens the lead
            tools["agent_messages"] = _messages_for(ctx, "main")
        if isinstance(stored, dict) and stored.get("capabilities"):
            from prophet_agent.runtime.capabilities import selection_context
            selected = stored["capabilities"]
            missing = [s["name"] for s in selected if s["kind"] == "tool" and s["name"] not in tools]
            if missing:
                raise ValueError("selected tools are no longer allowed for this mission: " + ", ".join(missing))
            context = selection_context(selected) + ("\n\n" + context if context else "")
            for item in selected:
                ctx.store.append_event_once(ctx.mission_id, "capability.loaded", {
                    "activation_id": item["kind"] + ":" + item["name"], "kind": item["kind"],
                    "name": item["name"], "sha256": item["sha256"]}, key="activation_id")
            cfg = replace(cfg, selections=tuple(selected))
        context = _dated(context, stored.get("today") if isinstance(stored, dict) else None)
        run_today = stored.get("today") if isinstance(stored, dict) else None
        if isinstance(stored, dict) and stored.get("research_plan"):
            plan_of_record = _research_plan(ctx, brain, goal, context, tools, run_today)
        research_plan.choose(goal, plan_of_record)
        if plan_of_record:
            context = (context + "\n\n" if context else "") + research_plan.block(plan_of_record)
    else:
        run_today = None
    from prophet_agent.runtime.capabilities import load_tools_tool, pending_tools
    tools = {**tools, "load_tools": load_tools_tool(tools)}
    tag = cfg.tag or f"d{cfg.depth}"
    seg_len = cfg.max_iterations
    started = time.time()
    rejected_finishes = 0     # consecutive finishes the evaluator turned down
    stated: dict = {}         # a sub-agent's last assessment that wrote something down
    report_written = ""       # the last conclusion this agent wrote, kept when a later finish leaves it blank
    best_done, calls_at_best = -1, 0   # most checklist items ticked so far, and the call count when that was reached
    stuck = None                       # (next checklist item, calls since the last newly ticked item)
    owed: dict | None = None           # research sent beside a tool call: it starts on the next step
    rounds, drafted = 0, False         # rounds of researchers since the last draft, and whether one has been written
    rescue = False                     # set by the first stall: the next step hands the stuck item to a fresh analyst
    contract_blocks = 0       # times a deterministic check sent a "met" answer back for more work
    repair_granted = False    # the one repair allowance, granted when a blocked answer met a spent tool budget
    for i in range(cfg.start, cfg.end):
        # Rebind discovery to the live permission set after any withdrawal in an earlier step.
        tools["load_tools"] = load_tools_tool({k: v for k, v in tools.items() if k != "load_tools"})
        if i and i % seg_len == 0:
            # A new part of the work starts here. The marker is an observation, so the planner and the replay see it.
            history.append({"kind": "continued", "segment": i // seg_len})
        out_of_calls = cfg.tool_budget is not None and _calls_used(history) >= cfg.tool_budget
        # Every step index is taken on every pass, including the forced finishes below. A finish that was decided outside
        # the ledger would shift the indices of later steps, and a resumed run would read the wrong stored outputs.
        _compact(ctx, brain, goal, history, memo, f"{tag}:{i}", view_chars=cfg.view_chars,
                 keep_recent=cfg.keep_recent, memory_chars=cfg.memory_chars,
                 boundary=i > 0 and i % seg_len == 0)
        note = _budget_note(i, cfg, history)
        if cfg.collaboration:
            from prophet_agent.runtime.agent_sessions import AgentSessions
            from prophet_agent.tools.agent_messages_tool import agent_messages_tool
            after = max((int(m["seq"]) for h in history if h.get("kind") == "agent_inbox"
                         for m in h.get("items", [])), default=0)
            inbox = ctx.step(f"messages:{tag}:{i}", lambda c: agent_messages_tool(
                AgentSessions(c.store), c.mission_id, cfg.agent_scope).fn(
                    {"action": "inbox", "after_seq": after, "limit": 30}, "inbox"))
            if inbox["items"]:
                history.append({"kind": "agent_inbox", **inbox})
        pending = pending_tools(list(cfg.selections), history) if cfg.depth == 0 else []
        if pending:
            note += ("\n\nExplicitly selected tools still awaiting successful execution: " + ", ".join(pending)
                     + ". Their contracts are loaded in the brief. "
                       "The task cannot be marked met while any remain unexecuted.")
        if (read_note := _skills_read_note(ctx)):
            note += "\n\n" + read_note
        if (folded := _folded_playbooks(history, memo)):
            note += "\n\n" + folded
        if (repeat_note := _repeat_error_note(history)):
            note += "\n\n" + repeat_note
        if (card := _state_card(history)):
            note += "\n\n" + card
        if cfg.depth == 0 and _wants_forecast(goal, plan_of_record):
            # The checklist is derived from the evidence on every step, so it cannot drift and a resumed run sees the same one.
            items = contracts.progress(history, run_root=SANDBOX_ROOT, wants_files=bool(FILES_GOAL.search(goal)),
                                       external=_wants_outside(goal, plan_of_record), asks=bool(ASKED_TO_ASK.search(goal)),
                                       measured=research_plan.measured(plan_of_record))
            opened = _open_point(history)
            note += "\n\n" + (OPEN_POINT_NOTE + "\n" + opened if opened else contracts.render_progress(items))
            if (asked := _asked_block(goal, "planner")):
                note += "\n\n" + asked
            if (horizon_line := horizon_note(goal, history, _forecast_from(plan_of_record, run_today))):
                note += "\n\n" + horizon_line       # the planner sees a mismatch while it can still forecast the right span
            if (short := _short_calls_note(cfg, history, items)):
                note += "\n\n" + short
            done_now, calls_now = sum(it.get("status") == "done" for it in items), _calls_used(history)
            if done_now > best_done:
                best_done, calls_at_best = done_now, calls_now
            if not opened and (idle := _idle_note(calls_now - calls_at_best, items)):
                note += "\n\n" + idle
            nxt_item = next((it for it in items if it.get("status") == "todo"), None)
            nxt = nxt_item["item"] if nxt_item else None
            if opened:
                nxt, nxt_item = opened[:900], None
            # The item's detail rides along for the rescue brief only (live retail_biz rep6: the ledger item's analyst got
            # the item's name, not the cell that closes it, and printed the scan 14 times). The dedup key stays the item.
            detail = nxt_item.get("detail") or "" if nxt_item else ""
            if rescue and (last := next((h for h in reversed(history) if h.get("kind") == "stall_rescue"), None)):
                # EPL 56465803 replay: the rescue analyst re-parsed the same 11-club table three more times. It is told
                # what the lead repeated, so it takes another route instead.
                detail = (detail + " " if detail else "") + (
                    f"The lead stalled repeating {last.get('repeated', 'one step')}. That result already exists, and a "
                    "second read or parse of it returns the same rows. Routes still open: another source, find_in_page on a "
                    "page already fetched, or a complete table; or the answer can say what is missing.")
            stuck = (nxt, rescue, detail, nxt_item.get("agent") if nxt_item else None) if nxt else None
            rescue = False
            _status(ctx, i, history, items, started)
        if (stall_note := _stall_notice(history, stuck[0] if stuck and not _open_point(history) else None)):
            note += "\n\n" + stall_note          # round 7: one repeat of the same result, so the planner is told it already exists
        if cfg.lane:
            # A research lane reads the board before it plans. The read is a ledger step, so what the lane saw is stored and a
            # replay sees the same messages whatever the other lanes have posted since (runtime/lanes.py).
            seen = max((int(m.get("seq", 0)) for h in history if h.get("kind") == "board"
                        for m in h.get("messages") or []), default=0)
            got = ctx.step(f"inbox:{tag}:{i}", lambda c, _seen=seen: c.store.board_read(
                c.mission_id, cfg.lane, after=_seen, limit=lanes.INBOX_LIMIT))
            if got:
                history.append({"kind": "board", "messages": got,
                                "note": "new messages for you on the research board; answer a question sent to you"})
        stored = _stored_step_name(ctx)
        # A resumed run follows the decision the ledger holds at this position: the harness's choice depends on the call
        # allowance, which grows when a run continues, so recomputing it could take the other path (live retail: "replay
        # diverged at step 48: the ledger has plan:d0:21, the program asked for auto:d0:21", and the mission failed).
        auto = (_harness_plan(goal, history, tools, lambda t: ctx.store.tool_results(ctx.mission_id, t), stuck,
                               _wants_forecast(goal, plan_of_record))
                if cfg.depth == 0 and not cfg.finish_now and not out_of_calls and cfg.auto_delegate
                and not (cfg.orchestrate and not any(h.get("kind") == "subagent" for h in history))
                and not (stored or "").startswith("plan:") else None)
        if auto is None and (stored or "").startswith("auto:") and cfg.depth == 0:
            auto = ctx.store.step_record(ctx.mission_id, ctx.step_idx + 1)["v"]      # the stored harness plan, replayed
        if auto is not None:
            plan = ctx.step(f"auto:{tag}:{i}", lambda c: auto)
        elif owed is not None:
            due, owed = owed, None
            plan = ctx.step(f"plan:{tag}:{i}", lambda c: {**new_work_ids(one_handover(due, history), history),
                                                          "out_of_calls": out_of_calls})
        else:
            # The allowance decision is stored with the plan (A5-07). A resumed run after a top-up recomputes out_of_calls as
            # False, but the stored plan was made when the allowance was spent, so the gates below read the stored value.
            exhausted = cfg.depth == 0 and lanes_exhausted(history)
            if exhausted:
                note += ("\n\n" + LANES_EXHAUSTED_NOTE)
            if (MAP_REMINDER and cfg.depth == 0 and plan_of_record.get("outside_research") and "driver_map" in tools
                    and impact_map.impact_map_for(history, goal)["empty"]):
                note += ("\n\n" + MAP_NOTE)
            if cfg.depth == 0 and rounds and not exhausted:
                draft_due = rounds >= (ROUNDS_AFTER_DRAFT if drafted else ROUNDS_TO_DRAFT)
                note += "\n\n" + _rounds_note(rounds, draft_due)
                # The draft note is advice. Delegate and lanes stay on offer: a counter does not choose the next action.
            # one_handover and new_work_ids run inside the step, so a stored plan replays as it was stored.
            if hasattr(brain, "after_repeat"):
                brain.after_repeat = bool(stall_note)
            plan = ctx.step(f"plan:{tag}:{i}", lambda c: {
                **new_work_ids(one_handover(
                    _decide_plan(brain, goal, tools, history, memo, context, note, finish_now=cfg.finish_now,
                                 out_of_calls=out_of_calls, nested=cfg.depth > 0), history), history),
                "out_of_calls": out_of_calls})
        spent = bool(plan.get("out_of_calls", out_of_calls))
        plan = as_question_action(plan)
        if cfg.depth == 0 and not spent and not cfg.finish_now:
            owed = also_handed_out(plan) or owed
        needs_swarm = cfg.orchestrate and cfg.depth == 0 and not any(h.get("kind") == "subagent" for h in history)
        if needs_swarm:
            from prophet_agent.runtime.commands import validate_orchestration_plan
            if refusal := validate_orchestration_plan(plan):
                history.append({"kind": "orchestration_required", "note": refusal})
                if i + 1 >= cfg.end:
                    return {"status": "checkpoint", "iterations": i + 1, "evidence": history, "reason": refusal}
                continue
        if pending and plan["action"] == "finish" and not cfg.finish_now:
            history.append({"kind": "selection_required", "tools": pending,
                            "note": "Finish refused: the selected tools have not run successfully yet. The task stays open "
                                    "until they do; any input they need can be found, or asked about."})
            if i + 1 >= cfg.end or spent:
                return {"status": "checkpoint", "iterations": i + 1, "evidence": history,
                        "reason": "selected tools have not run: " + ", ".join(pending), "pending_tools": pending}
            continue
        bench_notes: list[str] = []
        if plan["action"] == "finish":
            rounds, drafted = 0, True
        elif plan["action"] in ("lanes", "delegate") and not plan.get("auto"):
            rounds += 1
        if plan["action"] == "finish":
            obs = {"kind": "finish", "rationale": plan["rationale"]}
            if _conclusion(plan):
                obs["conclusion"] = _conclusion(plan)
            if cfg.depth == 0 and (judged := _estimates(plan, history)):
                obs["estimates"] = judged
            # A stored run that was judged here is replayed as it was: its next step is the evaluation, not another plan.
            if (cfg.depth == 0 and not spent and not cfg.finish_now and i + 1 < cfg.end
                    and _forecast_owed(plan_of_record, obs, history)):
                history += [obs, {"kind": "forecast_owed", "note": FORECAST_OWED}]
                continue
        elif plan["action"] == "ask_user" and (cfg.lane or cfg.depth > 0):
            # Round 20261202-164831 (EPL): four delegated sub-agents (not lanes) asked about date parsing, the calendar and the
            # value column seven times; the panel's three automatic answers ran out and the mission ended waiting_user after 16
            # minutes. Only the lead asks the person; a sub-agent of any kind posts its question to the lead.
            obs = {"kind": "ask_user", "error": "a research lane or sub-agent cannot ask the person. Post the question to the lead on the "
                   "board (board action=post to=lead kind=question) and carry on with what you can establish."}
        elif plan["action"] == "ask_user":
            # Mission 9 (M9-7): one question object, or more than four, is repaired in place; the notes ride on the observation.
            raw_qs, repair_notes = repair_questions(plan.get("questions", []))
            items = raw_qs if isinstance(raw_qs, list) else []
            open_dicts, repeated = _already_asked([q for q in items if isinstance(q, dict)], history)
            open_qs = open_dicts + [q for q in items if not isinstance(q, dict)]    # a non-object is left for the validator
            payload = {"questions": open_qs}
            # Mission 9 (task 2): an option that offers invented data in place of the real series is refused here, with the reason.
            problems = (validate_for_goal(payload, goal) + _option_figure_problems(open_qs, history, goal)
                        if open_qs or not repeated else ["every question was already asked and answered"])
            if problems and repeated:
                obs = {"kind": "ask_user", "error": "not asked again, the person already answered: " + "; ".join(repeated)
                       + ". The decision is in the decisions list; act on it."}
            elif problems:
                obs = {"kind": "ask_user", "error": "invalid questions: " + "; ".join(problems) + ". " + expected_shape()
                       + ("" if not repair_notes else " Repairs made: " + "; ".join(repair_notes) + ".")}
            elif not (str(plan.get("if_wrong") or "").strip() or HIGH_RISK.search(str(plan.get("rationale", "")))
                      or ASKED_TO_ASK.search(goal or "")):
                obs = {"kind": "ask_user", "error": "not asked: say in if_wrong what would change in the answer if you guessed "
                       "wrong, and why the evidence cannot settle it. When little would change, decide it yourself, state the "
                       "assumption in the answer and carry on."}
            else:
                # Pauses the run here. The answer, once given, is returned as the step's value. Questions that repeat an
                # earlier one are left out; the earlier answer stands.
                answers = ctx.step(f"ask:{tag}:{i}", lambda c: c.ask(payload))
                obs = {"kind": "ask_user", "questions": open_qs, "answers": answers}
                if repeated:
                    obs["not_asked_again"] = repeated
                if repair_notes:
                    obs["repair"] = repair_notes
        elif plan["action"] == "lanes":
            ran = lanes.run_lanes(ctx, brain, plan, tools, cfg, context, history, _one_agent, BRANCH_BLOCK,
                                  workers=cfg.lane_workers)
            history.extend(ran[:-1])
            obs = ran[-1]
        elif plan["action"] == "delegate":
            delegated = _delegate(ctx, brain, plan, tools, cfg, context, history)
            if plan.get("auto"):
                _tag_auto(delegated, plan)      # started by the harness, so each trigger fires once
            history.extend(delegated[:-1])
            obs = delegated[-1]
        else:
            name = TOOL_ALIASES.get(plan.get("tool", ""), plan.get("tool", ""))
            args = _repair_source(_drop_blank_keys(plan.get("args", {})), history)
            if isinstance(args, dict) and "rationale" in args:
                # No tool takes a rationale; it is the plan's own field (panel round 4, NVDA: "unknown arguments ['rationale']"
                # five times on sandbox_python). Derived from the stored plan, so a replay drops it alike.
                args = {k: v for k, v in args.items() if k != "rationale"}
            if name == "sandbox_python":
                args = _auto_carry(_carry_by_name(args, history, cfg.earlier_runs), history, cfg.earlier_runs)
            args, unsourced = _drop_unsourced_entities(args, history, goal)
            if name == "driver_map":
                args, bench_notes = prediction_quality.ground_benchmarks(args, history)
            if name == "scenario_forecast":
                args, _scaled = prediction_quality.scale_market_windows(args, history)
            args = _fill_data_end(name, args, history)
            stand_in = (stand_in_reason(str(args.get("code") or ""), goal)
                        if name == "sandbox_python" and isinstance(args, dict) else None) or \
                _typed_table_refusal(name, args, history, goal)
            if stand_in:
                obs = {"kind": "tool", "tool": name, "args": args, "error": stand_in}     # derived from args and goal: replays alike
            elif name not in tools:
                # Round 20261203-093650: nine calls of a researcher to sandbox_python, a tool it was never given, because the
                # lead's results it starts with came from that tool. The refusal names what the agent may call.
                # Mission 17 (audit): only the first 30 names were listed, with no suggestion. Now the nearest names come first,
                # then every tool this agent has.
                import difflib
                near = difflib.get_close_matches(str(name), list(tools), n=3, cutoff=0.55)
                have = ", ".join(sorted(tools))
                obs = {"kind": "tool", "tool": name, "args": args,
                       "error": f"unknown tool {name!r}" + (f"; did you mean {', '.join(near)}?" if near else "")
                                + (f"; this agent can call: {have}; load_tools shows a contract" if have else "")}
            else:
                if name == "scenario_forecast":
                    # Centre gate (owner decision, 2026-12-07): the drivers this mission's driver_scan adopted out of sample are
                    # read from the ledger here and passed in; a planner value under the same key is replaced.
                    from prophet_agent.runtime.driver_quality import adopted_driver_ids
                    args = {**args, "_tested": adopted_driver_ids(history), "_fit": bool(plan.get("auto"))}
                refusal = None
                if name == "scenario_forecast" and isinstance(args.get("scenarios"), list):
                    # Refused before it runs: a shift must cite a source this mission returned (see scenario_evidence_refusal).
                    from prophet_agent.runtime.prediction_quality import scenario_evidence_refusal
                    refusal = scenario_evidence_refusal(args["scenarios"], history)
                    if not refusal and not plan.get("auto"):
                        # A harness call (a relabel or re-price it makes itself) is not the lead's label to correct.
                        from prophet_agent.runtime.prediction_quality import (
                            scenario_market_label_refusal,
                            scenario_model_label_refusal,
                        )
                        refusal = (scenario_market_label_refusal(args["scenarios"], history)
                                   or scenario_model_label_refusal(args["scenarios"], history))
                elif name == "driver_map":
                    # Refused before it runs: a finding must cite a source this mission returned (see driver_evidence_refusal).
                    # Live planners send records, drivers, or omit action; the tool reads those as a record, so the check does too.
                    from prophet_agent.runtime.prediction_quality import driver_evidence_refusal
                    from prophet_agent.tools.fundamentals_tool import stored_map_args
                    mapped = stored_map_args(args)
                    if mapped and mapped.get("action") == "record" and isinstance(mapped.get("findings"), list):
                        refusal = driver_evidence_refusal(mapped["findings"], history)
                if refusal:
                    if _refused_unchanged(name, args, history):
                        # Round 20261206-060629 (SPX): a refused scenario_forecast was sent again unchanged until the stall rule
                        # ended the run. Refused again either way; the note says what has to change before it can pass.
                        refusal += (" The same call was just refused and nothing has run since: change the probability or the "
                                    "shift of the named scenario, or drop it, then call again.")
                    obs = {"kind": "tool", "tool": name, "args": args, "error": refusal, "rejected": True}
                elif (pos := _repeat_of(name, args, history)) is not None:
                    obs = _repeat_obs(name, args, history, pos)     # not sent again: the earlier result stands
                elif _ledger_skipped_act(ctx, f"act:{tag}:{i}"):
                    # Follows the ledger: a stored run that did not call the tool here (it was not offered then) is replayed
                    # the same way, so a tool set that grew between parts cannot shift the step indices.
                    obs = {"kind": "tool", "tool": name, "args": args, "error": f"unknown tool {name!r}"}
                else:
                    obs = ctx.step(f"act:{tag}:{i}", lambda c: _act(c, tools[name], name, args, tools))
        if obs.get("kind") == "tool" and obs.get("tool") == "driver_map" and bench_notes:
            obs["benchmarks_note"] = "; ".join(bench_notes)[:1200]
        if obs.get("kind") == "tool" and obs.get("tool") == "driver_map" and "result" in obs:
            from prophet_agent.runtime.driver_quality import citation_note
            if note := citation_note(obs.get("args"), history, goal):
                obs["sources_note"] = note
        if obs.get("kind") == "tool" and obs.get("args") is args and unsourced:
            obs["entities_note"] = (f"expected_entities was left out: {', '.join(unsourced[:6])} appear in no fetched data and "
                                    "not in the request, so they came from memory, which is older than today. Read the "
                                    "members from the fetched table, then state them")
        if obs.get("kind") == "tool":
            obs.setdefault("step", len(history) + 1)     # the number read_observation pages back by (1-based, as evidence shows)
            note = _coverage_note(obs, history)
            if note:
                obs["coverage_note"] = note
            if obs.get("tool") in ("web_fetch", "find_in_page", "download_web_data"):
                _dead_page_help(obs, history)
            if obs.get("error") and "source needs run_id" in str(obs["error"]):
                _run_id_help(obs, history)
            if (verdicts := contracts.panel_verdicts(obs, history)) is not None:
                obs["verdicts"] = verdicts          # derived from stored results, so a replay derives the same
        history.append(obs)

        # A sub-agent that re-sends a call it already made gets nothing new from it, so its first refused repeat is the stall,
        # not its third. Round 20261205-080945, AURATE a2: five identical web_fetch calls, each answered with the repeat note,
        # then a partial report at its 29th step. A repeat that was itself rejected is not charged, so the rule below keeps it.
        # Mission 16: one answered repeat is not a stall (it costs no call and now carries the earlier result). The stall is
        # SUB_REPEAT_RUN repeats with no new successful call between them.
        repeat_now = (cfg.depth > 0 and obs.get("kind") == "tool" and obs.get("repeat_of") is not None
                      and not obs.get("rejected") and _repeats_since_progress(history) >= SUB_REPEAT_RUN)
        if (obs.get("kind") == "tool" and (repeat_now or _stalled(history, cfg.stall_window))) or _delegate_loop(history):
            if (cfg.depth == 0 and not cfg.finish_now and not out_of_calls and i < cfg.end - 1
                    and _pivot(history, "stall", _stall_label(_stalled_on(history, cfg.stall_window) or [obs], history))):
                continue
            if (LAST_TURN and cfg.depth == 0 and not cfg.finish_now
                    and not (_stored_step_name(ctx) or "").startswith("evalstall:")
                    and not out_of_calls and i < cfg.end - 1
                    and not any(h.get("kind") == "pivot" and h.get("why") == "last_turn" for h in history)):
                history.append({"kind": "pivot", "why": "last_turn", "note": LAST_TURN_NOTE})
                continue
            if (cfg.depth > 0 and not out_of_calls and i < cfg.end - 1
                    and _pivot(history, "stall", _stall_label(_stalled_on(history, cfg.stall_window) or [obs], history), note=SUB_PIVOT_NOTE,
                               limit=MAX_SUB_PIVOTS, since_progress=True)):
                # Mission 16: batch 97 withdrew the re-sent tool here. The lane survey found 36 of 40 repeat-stopped lanes
                # re-sent the withdrawn tool, 71 unknown-tool errors in all, so a pivot no longer removes tools. Histories
                # that hold a "withdrawn" record from before still honour it (read at the top of _run), so they replay alike.
                continue
            # Repeating the same call will not help. Judge what was found so far: a best answer, labelled partial,
            # beats an empty "stalled".
            verdict = ctx.step(f"evalstall:{tag}:{i}", lambda c: brain.decide(_eval_messages(goal, history, memo, context, bool(cfg.depth)),
                                                                          EVAL_SCHEMA, "eval"))
            if cfg.depth > 0:
                # A sub-agent's report goes to the lead, not to the person: the lead's answer writer turned a stalled research
                # lane into an S&P 500 forecast (round 20261201-100524, SPX a3). Its report is what it found, marked partial.
                why = ("it kept repeating the same step (" + _stall_label(_stalled_on(history, cfg.stall_window) or [obs], history) + ")")
                settled = _stall_settles(verdict, history)
                if settled is not None:
                    return {"status": "met", "iterations": i + 1, "evidence": history, "answer": settled,
                            "criteria": verdict.get("criteria") or [], "findings": verdict.get("findings") or [],
                            "figures": verdict.get("figures") or [],
                            "limits": (f"stopped when {why[3:]}; still open: " + str(verdict.get("reason") or "")).strip()[:400]}
                return {"status": "partial", "iterations": i + 1, "evidence": history, "criteria": verdict.get("criteria") or [],
                        "answer": partial_report(history, why, verdict.get("reason", ""), verdict.get("answer", "")),
                        "reason": "The analysis kept repeating the same step, so this report rests on what was found "
                                  "before that.", "stalled": True}
            draft = _gap_draft(verdict)
            written = _compose(ctx, brain, f"composestall:{tag}:{i}", goal, history, memo, context, draft)
            text = written if written is not None else verdict.get("answer", "")
            named = contracts.check_answer_files(text, history)
            if named is not None and not named["ok"] and verdict["verdict"] != "impossible":
                fixed = _compose(ctx, brain, f"filesstall:{tag}:{i}", goal, history, memo, context, text,
                                 fixes=contracts.summarise([named]))
                if fixed is not None and fixed.strip():
                    text = fixed
            # Round 7: the reason names the repeated step, and keeps the words the outcome mapping reads as reason "stalled".
            reason = ("The analysis kept repeating the same step (" + _stall_label(_stalled_on(history, cfg.stall_window) or [obs], history)
                      + "), so this answer rests on what was found before that.")
            failures: list[str] = []
            if text.strip() and verdict["verdict"] != "impossible" and cfg.depth == 0:
                # Audit M10 (2026-11-27): a stalled run returned its answer with no answer checks, and the VN notebook's third
                # turn sent a forecast of an interpolated series as "Vietnam's unemployment rate". The stall answer meets the
                # same claim checks and figure checks as a finished one, with one rewrite each.
                claims = contracts.blocking(contracts.check_answer(text, history, run_root=SANDBOX_ROOT, goal=goal))
                if claims:
                    fixed = _compose(ctx, brain, f"claimsstall:{tag}:{i}", goal, history, memo, context, text,
                                     fixes=contracts.summarise(claims))
                    if fixed is not None and fixed.strip():
                        text = contracts.finishing_sentences(fixed, history)
                        claims = contracts.blocking(contracts.check_answer(text, history, run_root=SANDBOX_ROOT, goal=goal))
                # Panel round 20261207-022637 (AURATE, "kept as genuine policy moves"): the finished-answer and gap-answer paths take
                # an uncited cause out (and make the other fixes stored data alone gives) when the rewrite kept it; this path
                # stopped after one rewrite, so the answer left blocked on a phrase the harness can remove. Same fixes here.
                text, claims = _mechanical_pass(text, history, claims, goal)
                bad = _untraced(ctx, text, history, goal, run_today)
                if bad:
                    repaired = _compose(ctx, brain, f"repairstall:{tag}:{i}", goal, history, memo, context, text, bad)
                    if repaired is not None and repaired.strip():
                        text = repaired
                        claims = contracts.blocking(contracts.check_answer(text, history, run_root=SANDBOX_ROOT, goal=goal))
                        text, claims = _mechanical_pass(text, history, claims, goal)
                failures = [c["name"] for c in claims]
                if failures:
                    reason += " It still states something the analysis output does not support: " + contracts.summarise(claims)
            if text.strip() and verdict["verdict"] != "impossible":
                out = {"status": "partial", "iterations": i + 1, "answer": text, "evidence": history, "reason": reason}
                if failures:
                    out["contract_failures"] = failures
                return out
            return {"status": "stalled", "iterations": i + 1, "evidence": history, "reason": reason}

        last = i == cfg.end - 1
        # The gate must judge a step the same way in every part: `last` moves with cfg.end, so a finish that ended part 1 was
        # judged by the evaluator then but refused on resume (replay diverged). at_part_end is fixed by the step index.
        at_part_end = (i + 1) % seg_len == 0
        # The evaluator is a judgement on a finished piece of work, so it runs when the planner says it is done, or on the
        # last step of this run to turn whatever was found into an answer or a checkpoint. Between those, it only costs time.
        # The evaluator also runs at the end of each part. The stored evaluation then replays at the same position when
        # the next part continues from there, so both runs ask the ledger for the same steps in the same order.
        if plan["action"] != "finish" and not last and not spent and not at_part_end:
            continue
        # A finish with a stored forecast is written before it is judged. SciRes-20261124-124543 refused the
        # 400-character rationale. The evaluator now sees the written answer. A resume replays the same step.
        judge_context, settled_map = context, {}
        prewritten, notes = None, []
        report_written = _conclusion(plan) or report_written     # a finish that leaves it blank does not undo the one before
        # A sub-agent starts with the lead's results, so its history holds the lead's forecast verdict too. Its pre-written
        # finish then came out as the lead's forecast (SPX a5, AUUNEMP a14 in round 20261201-122033: "The forecast for the
        # S&P 500 index over the next 24 months...") and was judged against the research brief. A sub-agent is judged on its
        # own evidence.
        # Round 20261211-062238 (EPL effca471): a season simulation stores no health verdict, so its finish was judged on the
        # 400-character rationale. The rationale was cut at "xG weight was set to 1 but the 2025/26 results file contains ",
        # and five evaluations refused it for not saying xG was unused, while the written answer said so in bold. A stored
        # season simulation is written before it is judged too; the rationale is only the writer's draft.
        season = False
        if plan["action"] == "finish" and cfg.depth == 0 and not _stored_health_verdict(history):
            from prophet_agent.runtime import league_table
            season = bool(league_table.table_markdown(history))
        # 2026-12-22: only a forecast was written first, so an election, policy or social question was judged on the rationale and
        # its answer was written after the verdict, unread. Every finish of the lead that has evidence is now written, then judged.
        forecast = bool(_stored_health_verdict(history)) and not season
        if plan["action"] == "finish" and cfg.depth == 0 and (forecast or season or _own_progress(history) > 0
                                                             or any(h.get("kind") == "subagent" for h in history)):
            # The health verdict is stated beside the conclusion, since a rationale once misread it (SciRes-20261124-124543).
            draft = _conclusion(plan) or ("" if forecast else str(plan.get("rationale") or "").strip() or "The work is complete.")
            if forecast:
                draft = (draft + "\n\n" + _answer_channel(history).split(": ", 1)[-1].strip()).strip()
            prewritten = _prewrite(ctx, brain, tag, i, goal, history, memo, context, draft, run_today)
            if prewritten and prewritten.strip():
                settled_map, notes = judge_facts(prewritten, history, goal, run_today, pages=_web_evidence(ctx))
                settled_map = settled_map if evaluator_reads_settled() else {}
                settled = (SETTLED_HEADER + "\n" + "\n".join(f"- {k}: {v}" for k, v in settled_map.items())
                           if settled_map else "")
                judge_context = (((context + "\n\n") if context else "") + (settled + "\n\n" if settled else "")
                                 + "Written answer to judge:\n" + prewritten.strip())
        elif cfg.depth > 0 and _conclusion(plan):
            # 2026-12-22: a researcher was asked for a report with a claim line per source and had 400 characters to finish in, so the
            # judge wrote the report from the evidence, or refused it for not being there. The report is now the researcher's own.
            prewritten = _conclusion(plan)
            judge_context = ((context + "\n\n") if context else "") + "Written answer to judge:\n" + prewritten
        if plan["action"] == "finish" and cfg.depth == 0:
            # What the checks and the checklist still show as open goes to the evaluator as advice; it decides if it matters.
            if _wants_forecast(goal, plan_of_record):
                items = contracts.progress(history, run_root=SANDBOX_ROOT, wants_files=bool(FILES_GOAL.search(goal)),
                                           external=_wants_outside(goal, plan_of_record), asks=bool(ASKED_TO_ASK.search(goal)),
                                       measured=research_plan.measured(plan_of_record))
                left = [it["item"] for it in items if it.get("status") == "todo"]
                if left:
                    notes = [*notes, {"name": "checklist", "detail": "usual steps not seen in the evidence: " + "; ".join(left)}]
            advice = advice_block(notes)
            if advice:
                judge_context = advice + ("\n\n" + judge_context if judge_context else "")
        eval_schema = sub_eval_schema(cfg) if cfg.depth else eval_schema_for()
        # The judge is not shown the reader's objections. COFFEE (2026-12-23): the reader took a price a researcher had mistyped
        # (181.40 for 281.40) over the price file, and the judge, shown the objection, refused four answers that had it right.
        judged = [h for h in history if not h.get("review")]
        written = prewritten if plan["action"] == "finish" and cfg.depth == 0 else None
        verdict = ctx.step(f"eval:{tag}:{i}", lambda c: _judge_finish(c, brain, goal, judged, memo, judge_context, eval_schema,
                                                                     f"{tag}:{i}", cfg.depth, answer=written))
        # The evaluator may find that one decision by the person would change the answer. It is asked once per run,
        # then the evaluator judges again with the answer in the evidence.
        # Round 20261202-144026 (AURATE, AUUNEMP, SPX): evaluators of sub-agents asked the person ("which budget balance figure",
        # "which source page"), once per sub-agent. Each question paused the whole mission, the panel's three automatic answers
        # ran out, and three missions ended waiting_user after 25 to 34 minutes. A sub-agent does not ask the person (its
        # planner is refused the same way); only the lead's evaluator does, and it asks once.
        qs = _usable_questions(verdict, goal) if verdict["verdict"] != "met" and cfg.depth == 0 and not cfg.lane else None
        if qs:
            qs, _ = _already_asked(qs, history)
        if qs and not any(h.get("kind") == "evaluator_question" for h in history):
            answers = ctx.step(f"evalask:{tag}:{i}", lambda c: c.ask({"questions": qs}))
            history.append({"kind": "evaluator_question", "questions": qs, "answers": answers})
            verdict = ctx.step(f"eval2:{tag}:{i}", lambda c: brain.decide(_eval_messages(goal, history, memo, judge_context, bool(cfg.depth)),
                                                                       eval_schema, "eval"))
        if cfg.depth == 0 and settled_map:
            verdict, dropped = drop_settled_gaps(verdict, set(settled_map))
            for g in dropped:
                try:
                    ctx.store.append_event_once(ctx.mission_id, "eval.gap_dropped",
                                                {"id": f"{tag}:{i}:{g.get('refers_to')}", "step": i,
                                                 "refers_to": g.get("refers_to"), "kind": g.get("kind"),
                                                 "detail": str(g.get("detail") or "")[:300]}, key="id")
                except Exception:          # noqa: BLE001 - the record is a side effect, never a reason to lose a finish
                    pass
        # The four prose overrides that matched the evaluator's wording to undo a refusal (level sentence, driver map demand,
        # monthly table, quotes from another draft) were retired on 2026-12-13 (architecture review epic 3, S-eval-3): over the
        # 54 lead refusals of the 121 kept panel missions none of them changed a verdict, and since evaluator.v16 the checks
        # that passed are given to the evaluator as settled facts, which is where that authority now lives.
        evidenced = (a2a.outcome(a2a.check_criteria({"done_when": list(cfg.done_when)}, verdict.get("criteria"), history))
                     if cfg.depth > 0 and cfg.done_when else "incomplete")
        if (cfg.depth > 0 and plan.get("action") == "finish" and verdict.get("verdict") == "not_met"
                and not _untried_step(verdict, history) and _delivers(verdict)
                and (rejected_finishes >= 1 or _step_already_made(verdict, history) or evidenced != "incomplete")):
            # Mission 17: a refusal whose own criteria marks show every done-when item met or unavailable on the agent's own
            # calls names no gap left, so it is accepted at once, with the unavailable items as limits.
            # Mission 16 (lane survey): 23 of 69 sub-agents ended partial on two refused finishes, and 22 of those refusals
            # named no step left to try ("not yet released", "PDF 404", "403 on every primary domain"). A refusal that names
            # a call the lane already made is met with limits at once; one that names no call sends the lane back once (its
            # prose may still name a gap), and a second such refusal is met with limits, not partial. The lead reads the
            # limits with the findings. A refusal that names a call still to make keeps the two-refusal rule below.
            verdict = {**verdict, "verdict": "met", "limits": str(verdict.get("reason") or "")[:400]}
        if verdict["verdict"] == "met":
            answer = verdict.get("answer", "")
            # A finish that already wrote the answer keeps that text. The evaluator judged it. A second write
            # would replace it with the evaluator's schema-bound draft.
            if prewritten and prewritten.strip():
                answer = prewritten.strip()
            else:
                # A verdict can say "met" and carry no answer (a reply cut short, or a model that only gave its reason).
                # The writer then works from the reason and the evidence; "met" with nothing to read is never returned.
                written = _compose(ctx, brain, f"compose:{tag}:{i}", goal, history, memo, judge_context,
                                   answer or report_written or verdict.get("reason", ""))
                if written is not None:
                    answer = written
            if not answer.strip():
                if not last and not spent:
                    history.append({"kind": "evaluation", "verdict": "not_met",
                                    "missing": "the goal looks met, but no written answer was given; state the answer"})
                    continue
                return {"status": "partial", "iterations": i + 1, "answer": "",
                        "reason": "The analysis finished but no written answer was produced.", "evidence": history}
            # A model saying it is finished is a claim; the checks run on the evidence. A blocking failure goes back to the
            # planner as work to do, at most MAX_CONTRACT_BLOCKS times, then the answer leaves labelled partial.
            # The horizon check is the goal's own (the request is in the goal text), so it runs for the goal and not for a
            # delegated sub-agent, whose brief may name a span of its own.
            horizon = horizon_checks(goal, history, _forecast_from(plan_of_record, run_today)) if cfg.depth == 0 else []
            if cfg.depth == 0:                       # the lead's prediction is drawn, and its centre line is not flat
                # Round 20261129-203444 (AUUNEMP, SPX): a range copied wrong and a missing sentence of stored figures were
                # sent to the planner as "fix the cause with a tool call", and both missions ended partial on them. The
                # fixes that follow from stored data alone are made in the words first; what still fails blocks as before.
                wording = [c for c in contracts.blocking(prediction_quality.prediction_checks(history, goal, answer))
                           if c["name"] in MECHANICAL_FIXES]
                if wording:
                    answer = _mechanical_fixes(answer, history, wording)
                horizon = horizon + prediction_quality.prediction_checks(history, goal, answer)
                _record_check_errors(ctx, horizon)
            blocked = contracts.blocking(contracts.check_evidence(_gated_history(history, cfg.depth), run_root=SANDBOX_ROOT) + horizon)
            if (blocked and out_of_calls and not repair_granted and cfg.depth == 0 and cfg.tool_budget is not None
                    and _may_block_again(history, blocked) and not last and not cfg.finish_now):
                # The tool budget is spent, so the fix could not run and the answer would leave partial for want of one call.
                # Live (WTI rep2 and retail rep1, 2026-11-22) both blocked answers met a spent budget. One allowance, for this
                # fix only, goes to the config and to the runtime's own limit, so the planner's notes and the enforcement agree.
                repair_granted = True
                cfg.tool_budget += REPAIR_CALLS
                runtime_budget = getattr(getattr(ctx, "rt", None), "budget", None)
                if isinstance(runtime_budget, dict) and runtime_budget.get("max_tool_calls") is not None:
                    runtime_budget["max_tool_calls"] = int(runtime_budget["max_tool_calls"]) + REPAIR_CALLS
                contract_blocks += 1
                history.append({"kind": "evaluation", "verdict": "not_met", "contract": [c["name"] for c in blocked],
                                "missing": "A required check failed on the evidence: " + contracts.summarise(blocked)
                                + f". Finish stays on offer if the answer already holds the repair. A repair allowance of {REPAIR_CALLS} "
                                "tool calls was granted for this fix only." + ACCEPTED_NOTE + _market_hint(history)})
                continue
            if blocked and _may_block_again(history, blocked) and not last and not out_of_calls and not cfg.finish_now:
                contract_blocks += 1
                history.append({"kind": "evaluation", "verdict": "not_met", "contract": [c["name"] for c in blocked],
                                "missing": "A required check failed on the evidence: " + contracts.summarise(blocked)
                                + ". Finish stays on offer if the answer already holds the repair." + ACCEPTED_NOTE + _market_hint(history)})
                continue
            if (blocked and (last or out_of_calls) and cfg.depth == 0 and not cfg.finish_now
                    and _may_block_again(history, blocked)):
                # Round 20261212-150513 (GOLD): the last step of the part finished, the evaluator passed it, and
                # model_probability_traced blocked it with the exact call to make. A "not met" verdict on the last step is a
                # checkpoint; a blocked "met" one ended partial, so the fix the check named never got its turn. It is a
                # checkpoint too: the next part replays to here, where the step is no longer the last, and the block goes to
                # the planner as work to do under the same MAX_CONTRACT_BLOCKS bound.
                return {"status": "checkpoint", "iterations": i + 1, "segment": cfg.segment, "evidence": history,
                        "reason": "A required check failed on the evidence: " + contracts.summarise(blocked),
                        "draft": answer, "memory": memo.text}
            if blocked:
                return {"status": "partial", "iterations": i + 1, "answer": answer, "evidence": history,
                        "reason": "This answer did not pass every required check: " + contracts.summarise(blocked),
                        "contract_failures": [c["name"] for c in blocked]}
            if (cfg.reader_review and cfg.depth == 0 and prewritten and not last and not out_of_calls and not cfg.finish_now
                    and not any(h.get("review") for h in history)):
                objections = _reader_review(ctx, brain, f"review:{tag}:{i}", goal, history, memo, judge_context)
                if objections:
                    history.append({"kind": "evaluation", "verdict": "not_met", "review": objections,
                                    "missing": REVIEW_NOTE + "\n" + objections})
                    continue
            answer, fixed = snap(answer, history, goal)          # a copying slip in a large figure is corrected, not argued over
            # ...and a copying slip in a station table's day cell, set to the forecast's own value for that station and day.
            answer, table_fixed = contracts.snap_tables(answer, history)
            answer += snap_note([*fixed, *table_fixed])
            answer = contracts.finishing_sentences(answer, history)    # follows from the stored flat_expected verdict
            # The answer's plain claims (a cycle, the best rule, a total the pack withheld) are checked against the stored
            # output. The fix is in the words, so the composer rewrites once; a claim still wrong after that leaves partial.
            # Round 4: these checks were built (C3a) and tested but never called here, so none ran live.
            claims = contracts.blocking(contracts.check_answer(answer, history, run_root=SANDBOX_ROOT, goal=goal)) if cfg.depth == 0 else []
            # Round 10 (AUUNEMP): the one rewrite moved "no level shifts" to another sentence and the run ended partial. A
            # second rewrite is told the claim it kept; the step names differ, so a replay reads each stored rewrite.
            fixed_before: list[str] = []
            for attempt in range(CLAIM_REWRITES if claims else 0):
                # Round 14 (GISTEMP): the first rewrite corrected the shift dates, a second claim then blocked it, and the
                # second rewrite brought the wrong dates back. Each rewrite is also told what earlier ones fixed.
                fixes = contracts.summarise(claims)
                if fixed_before:
                    fixes += " Keep these earlier corrections: " + " ".join(fixed_before)
                rewritten = _compose(ctx, brain, f"claims:{tag}:{i}" + (f":{attempt}" if attempt else ""), goal, history, memo,
                                     context, answer, fixes=fixes)
                fixed_before.append(contracts.summarise(claims))
                if rewritten is None or not rewritten.strip():
                    break
                # Round 12 (AUUNEMP): the rewrite dropped the level sentence added above, and the run ended partial on it.
                answer = contracts.finishing_sentences(rewritten, history)
                claims = contracts.blocking(contracts.check_answer(answer, history, run_root=SANDBOX_ROOT, goal=goal))
                if not claims:
                    break
            if claims and {c["name"] for c in claims} & MECHANICAL_FIXES:
                # Round 13 (AUUNEMP): both rewrites kept "kept as genuine regime changes". The fix the check asks for is to
                # take the cause out, so it is done here rather than ending the run on that phrase. Round 20261128-151151
                # (SPX, AUUNEMP): a moving line called flat survived both rewrites; its correct sentence is stored data.
                answer = _mechanical_fixes(answer, history, claims)
                claims = contracts.blocking(contracts.check_answer(answer, history, run_root=SANDBOX_ROOT, goal=goal))
            if claims:
                return {"status": "partial", "iterations": i + 1, "answer": answer, "evidence": history,
                        "reason": "This answer states something the analysis output does not support: "
                                  + contracts.summarise(claims),
                        "contract_failures": [c["name"] for c in claims]}
            from prophet_agent.runtime import league_table
            if league_table.table_markdown(history):
                # Round 20261130-101126 (EPL): typed team lines whose figures the simulation does not hold go before the
                # figure check (the computed table carries every club's figures), not after a round of gathering.
                answer = league_table.strip_team_tables(answer, history)
            answer = grounding.fix_rounded_figures(answer, history, goal, run_today)
            bad = _untraced(ctx, answer, history, goal, run_today)
            if bad and _corrections(history) < MAX_CORRECTIONS and not last and not out_of_calls and not cfg.finish_now:
                # Gather before repairing: the figure may simply be an output the analysis has not printed yet. The
                # planner is told which figures lack a source, and the answer is judged again after it works.
                history.append({"kind": "evaluation", "verdict": "not_met", "missing": _missing_figures_text(bad),
                                "unverified": bad})
                continue
            pre_repair = None
            if bad:
                # Repair pass: the figures must come from the evidence or be left out. Figures that still lack a source
                # after the gathering rounds are removed, and the answer says what is not available.
                pre_repair = answer
                repaired = _compose(ctx, brain, f"repair:{tag}:{i}", goal, history, memo, context, answer, bad)
                if repaired is None:
                    fixed = ctx.step(f"repair:{tag}:{i}", lambda c: brain.decide(
                        _repair_messages(goal, history, memo, answer, bad, context), EVAL_SCHEMA, "eval"))
                    repaired = fixed.get("answer", "") or ""
                answer = repaired
                if not answer.strip():
                    return {"status": "partial", "iterations": i + 1, "answer": "",
                            "reason": "The results did not support a written answer.", "evidence": history}
                # Round 20261128-222642 (AUUNEMP, GOLD): the repair rewrite dropped the level sentence added above, and the
                # check below blocked the answer on it. Sentences that follow from stored results are added again.
                answer = contracts.finishing_sentences(answer, history)
                answer = grounding.fix_rounded_figures(answer, history, goal, run_today)
                bad = _untraced(ctx, answer, history, goal, run_today)
            if pre_repair is not None and answer != pre_repair and cfg.depth == 0:
                # The claims above were checked on the text before the repair. The rewrite may have changed a claim the stored
                # output supports (a cycle, a benchmark), so the claims are checked again on the text that will be returned.
                stale = contracts.blocking(contracts.check_answer(answer, history, run_root=SANDBOX_ROOT, goal=goal))
                if stale and {c["name"] for c in stale} & MECHANICAL_FIXES:
                    answer = _mechanical_fixes(answer, history, stale)
                    stale = contracts.blocking(contracts.check_answer(answer, history, run_root=SANDBOX_ROOT, goal=goal))
                if stale:
                    return {"status": "partial", "iterations": i + 1, "answer": answer, "evidence": history,
                            "reason": "The repaired answer states something the analysis output does not support: "
                                      + contracts.summarise(stale),
                            "contract_failures": [c["name"] for c in stale]}
            if bad and cfg.depth > 0:
                # Mission 19: a lane's report goes to the lead, which cites only what a call printed. Lines whose figures no call
                # printed are left out and named in the limits; the rest of the report stands as met with those limits.
                stripped, taken = grounding.strip_unverified(answer, bad, history=history)
                if (stripped and taken and len(stripped) >= 0.4 * len(answer) and _own_progress(history) > 0
                        and not unverified(stripped, history, goal, run_today)):
                    stripped += _printed_instead(history, _removed_lines(answer, stripped))
                    return {"status": "met", "iterations": i + 1, "answer": stripped, "evidence": history,
                            "findings": verdict.get("findings") or [], "figures": verdict.get("figures") or [],
                            "criteria": verdict.get("criteria") or [],
                            "limits": ("left out because no call printed them: " + ", ".join(taken[:8]))[:400]}
            if bad:
                return {"status": "partial", "iterations": i + 1, "answer": answer,
                        "reason": UNVERIFIED_REASON,
                        "unverified": bad, "evidence": history}
            out = {"status": "met", "iterations": i + 1, "answer": answer, "evidence": history}
            if cfg.depth:
                out["findings"], out["figures"] = verdict.get("findings") or [], verdict.get("figures") or []
                out["criteria"] = verdict.get("criteria") or []
                if verdict.get("limits"):
                    out["limits"] = verdict["limits"]
            return out
        if verdict["verdict"] == "impossible":
            return {"status": "impossible", "iterations": i + 1, "reason": verdict["reason"], "evidence": history}
        if cfg.depth and (str(verdict.get("answer") or "").strip() or verdict.get("findings")):
            stated = verdict
        if cfg.depth == 0 and verdict["verdict"] == "not_met":
            # Round 20261202-055502 (AURATE): the evaluator said the scan's blockers had no ledger decision; its reason named the
            # ids and no way to record them. The lead read scan["blockers"] (a key that is not there), found nothing and finished
            # three more times until the mission ended partial. The check holds the one cell that closes it, in this run's names.
            try:
                undecided = contracts.check_scan_decisions(history, SANDBOX_ROOT)
            except Exception:                                      # the recipe is help, never a reason to fail the loop
                undecided = None
            if undecided is not None and not undecided["ok"] and "led.decide" not in str(verdict.get("reason") or ""):
                verdict["reason"] = f"{verdict.get('reason') or ''} {undecided['detail']}".strip()
        if cfg.finish_now:
            # The person asked for the answer now, or the time limit came. A best answer from the evidence, with what is
            # missing, beats no answer. It is checked like a finished one (31 December 2026) and stays partial, because the run
            # stopped before the goal was met.
            draft = _rejected_draft(verdict) if cfg.depth == 0 else _gap_draft(verdict)
            written = _compose(ctx, brain, f"compose:{tag}:{i}", goal, history, memo, context, draft)
            text = written if written is not None and written.strip() else verdict.get("answer", "")
            if cfg.depth == 0 and written is not None and written.strip():
                try:
                    out = _checked_rewrite(ctx, brain, tag, i, goal, history, memo, context, text,
                                           str(verdict.get("reason") or ""), _forecast_from(plan_of_record, run_today),
                                           run_today, "")
                    if out["status"] == "met":
                        out = {**out, "status": "partial", "reason": WRITTEN_EARLY_REASON}
                    return out
                except BudgetExceeded:      # the checks may not cost the person the answer already written
                    pass
            return {"status": "partial", "iterations": i + 1, "answer": text or "", "reason": verdict["reason"],
                    "evidence": history}
        if last or out_of_calls:
            # This part of the work is spent (its steps, or the tool calls allowed so far), and the goal is not met. That
            # is a checkpoint, not a failure: the person continues from here, and the stored steps replay before the loop
            # goes on. The draft is kept so "answer now" can still write what is established.
            out = {"status": "checkpoint", "iterations": i + 1, "segment": cfg.segment, "reason": verdict["reason"],
                   "draft": verdict.get("answer") or report_written, "evidence": history, "memory": memo.text}
            if cfg.depth:
                out["findings"], out["figures"] = verdict.get("findings") or [], verdict.get("figures") or []
                out["criteria"] = verdict.get("criteria") or []
            return out
        if plan["action"] == "finish":
            misdated = _misdated_rejection(verdict, history)
            if misdated:
                # The refusal rests on a figure put on the wrong date: it is answered, not counted toward the limit.
                history.append({"kind": "evaluation", "verdict": "not_met", "misdated": misdated,
                                "missing": verdict["reason"] + " Correction from the stored series: the refusal ties "
                                + "; ".join(misdated) + ". If that was the only gap, finish again with the same answer; "
                                "otherwise close the rest."})
                continue
            rejected_finishes += 1
            if (rejected_finishes == PIVOT_AFTER_REJECTIONS and cfg.depth == 0 and not cfg.finish_now
                    and _pivot(history, "rejected finishes: " + str(verdict.get("reason") or "")[:200])):
                continue
            if cfg.depth > 0 and rejected_finishes >= SUB_REJECTED_FINISHES:
                # Round 20261201-122033 (EPL): three of five lanes finished, were judged short, finished again and ran out of
                # steps with no report. The lead judges a sub-agent's report (as Claude Code's parent does); the sub-agent
                # hands back what it found, marked partial, with the evaluator's reading of what is missing.
                # Mission HOUSING (2026-12-22): a researcher had found the state's migration figures, its last assessment left the draft
                # blank, and the lead was handed none of them. What it wrote down before stands until something replaces it.
                return {"status": "partial", "iterations": i + 1, "evidence": history,
                        "answer": partial_report(history, "its finish was judged short of the brief twice",
                                                 verdict.get("reason", ""), report_written or verdict.get("answer") or stated.get("answer", "")),
                        "findings": verdict.get("findings") or stated.get("findings") or [],
                        "figures": verdict.get("figures") or stated.get("figures") or [],
                        "criteria": verdict.get("criteria") or [],
                        "reason": "The sub-agent finished short of its brief: " + str(verdict.get("reason") or "")[:300]}
            if rejected_finishes >= MAX_REJECTED_FINISHES:
                # The planner keeps saying it is done and the evaluator keeps saying it is not: more passes will not settle
                # it. Write up what is established, say what is not, and label it partial (seen live: 90 rejected finishes).
                draft = _rejected_draft(verdict)
                written = _compose(ctx, brain, f"composeloop:{tag}:{i}", goal, history, memo, context, draft)
                text = written if written is not None and written.strip() else verdict.get("answer", "")
                if text.strip() and cfg.depth == 0 and written is not None and written.strip():
                    return _checked_rewrite(ctx, brain, tag, i, goal, history, memo, context, text,
                                            str(verdict.get("reason") or ""), _forecast_from(plan_of_record, run_today),
                                            run_today, "The analysis could not close this gap: ")
                if text.strip() and cfg.depth == 0:
                    text = _without_unverified(ctx, brain, f"composeloopfix:{tag}:{i}", goal, history, memo, context, text,
                                               run_today) or text
                if text.strip():
                    out = {"status": "partial", "iterations": i + 1, "answer": text, "evidence": history,
                           "reason": "The analysis could not close this gap: " + verdict["reason"]}
                    if cfg.depth == 0:
                        text, wrong = _checked_gap_answer(ctx, brain, tag, i, goal, history, memo, context, text)
                        out["answer"] = text
                        if wrong:
                            out["reason"] += " The answer still states something the analysis output does not support: " \
                                + contracts.summarise(wrong)
                            out["contract_failures"] = [c["name"] for c in wrong]
                    return out
                return {"status": "stalled", "iterations": i + 1, "evidence": history}
            nxt = _untried_step(verdict, history) if cfg.depth else None
            history.append({"kind": "evaluation", "verdict": "not_met", **({"untried_step": nxt} if nxt else {}),
                            "missing": verdict["reason"]
                            + (f" The step still to try: {nxt['tool']}: {nxt['what']}." if nxt else "")
                            + " Your last finish was refused. The gap is named above. Finish stays on offer if the answer already "
                              "holds the repair, or if it says plainly what is established and what is not." + _market_hint(history)})
        else:
            rejected_finishes = 0
            history.append({"kind": "evaluation", "verdict": "not_met", "missing": verdict["reason"] + _market_hint(history)})
    # Unreachable: the last step of the part always returns above. Kept so a future edit cannot fall through silently.
    return {"status": "checkpoint", "iterations": cfg.end, "segment": cfg.segment,
            "reason": "this part of the work is spent", "evidence": history, "memory": memo.text}


def _market_hint(history: list) -> str:
    """The corrected scenario_forecast call, as text, when a 'market' label is refused; empty otherwise. Advice only."""
    try:
        hint = prediction_quality.market_fix_hint(history)
    except Exception:                                       # the hint is advice; the refusal stands without it
        return ""
    return " " + hint if hint else ""


def _misdated_rejection(verdict: dict, history: list) -> list[str]:
    """The evaluator's date-tied figures that the delivered series contradicts, once per refusal reason; none when there is no
    forecast pack to read or the same correction was already given."""
    reason = str(verdict.get("reason") or "")
    if not reason:
        return []
    pack = next((r.get("run_id") for h in reversed(history) if isinstance(h, dict) and h.get("kind") == "tool"
                 and h.get("tool") == "forecast_report" and "error" not in h
                 and isinstance(r := (h.get("full") if isinstance(h.get("full"), dict) else h.get("result")), dict)), None)
    if not isinstance(pack, str):
        return []
    try:
        from prophet_agent.tools.fundamentals_tool import _pack_input
        d = _pack_input(pack)
    except Exception:                                      # an unreadable pack leaves the refusal as it is
        return []
    found = grounding.misdated_figures(reason, d.get("dates") or [], d.get("history") or [])
    given = {m for h in history if isinstance(h, dict) and h.get("kind") == "evaluation" for m in h.get("misdated") or []}
    return [] if not found or set(found) <= given else found


ANSWER_SCOPED = frozenset({"answer_table_matches_data", "data_end_stated", "answer_band_matches_pack",
                           "league_claims_match_fit", "league_chances_match_sim", "market_stated", "answer_forecast_table_matches_pack",
                           "answer_ranges_match_pack", "answer_centre_matches_pack", "answer_market_range_matches_benchmark",
                           "combination_stated", "calibration_stated", "risk_stated", "answer_current_rate",
                           "members_stated", "combination_claims", "driver_claims_match_scan", "risk_readings_match",
                           "release_figures_match_calendar",
                           # Round 20261206-083521 (AURATE): a finished answer with three unlabelled judgement scenarios was
                           # stored as met. The gap-answer path did not run this check, so an answer written after refused
                           # finishes could ship the same gap unlabelled. Owner decision (2026-12-18): run it on that path too.
                           "scenarios_traced"})


def _gap_answer_claims(text: str, history: list[dict], goal: str) -> list[dict]:
    """The blocking checks on an answer's own words: the stated claims (latest value, data span, cycles...) and the answer
    checks among the prediction checks (table cells, data end, band, league claims, market)."""
    claims = contracts.blocking(contracts.check_answer(text, history, run_root=SANDBOX_ROOT, goal=goal))
    pq = [c for c in prediction_quality.prediction_checks(history, goal, text) if c.get("name") in ANSWER_SCOPED]
    return claims + contracts.blocking(pq)


def _checked_gap_answer(ctx: Ctx, brain: Any, tag: str, i: int, goal: str, history: list[dict], memo: Memo, context: str,
                        text: str) -> tuple[str, list[dict]]:
    """A partial answer written after too many refused finishes, checked like a finished one and rewritten once.

    Round 20261128-125459: three of six missions ended through this path, and none of the answer checks ran on it. EPL
    shipped a standings table with 101 cells that disagree with the printed table and four clubs not in the league, and
    AUUNEMP "4.1% in October 2026 (the latest official figure)" where the series it forecast ends at 4.865. The checks now
    run here; the composer rewrites once with the fixes; what is still wrong is returned for the reason."""
    # Round 20261129-125726 (AUUNEMP): this path never added the sentences that follow from stored results, and the answer
    # ended partial on the missing level sentence.
    # Round 20261201-190738 (SPX): "11,640" for a printed 11,635.5 reached a partial answer as an unverified figure; the
    # copying slip is corrected here as it is on a finished answer.
    text, slipped = snap(text, history, goal)
    text += snap_note(slipped)
    text = contracts.finishing_sentences(text, history)
    wrong = _gap_answer_claims(text, history, goal)
    if not wrong:
        return text, []
    rewritten = _compose(ctx, brain, f"gapclaims:{tag}:{i}", goal, history, memo, context, text,
                         fixes=contracts.summarise(wrong))
    if rewritten is not None and rewritten.strip():
        text = contracts.finishing_sentences(rewritten, history)
        wrong = _gap_answer_claims(text, history, goal)
    if {c["name"] for c in wrong} & MECHANICAL_FIXES:
        text = _mechanical_fixes(text, history, wrong)
        wrong = _gap_answer_claims(text, history, goal)
    return text, wrong


WRITTEN_EARLY_REASON = ("The answer passed its checks, but it was written before the run finished: you asked for it, "
                        "or the time limit came.")


def _checked_rewrite(ctx: Ctx, brain: Any, tag: str, i: int, goal: str, history: list[dict], memo: Memo, context: str,
                     text: str, refused: str, forecast_today: str | None, today: str | None, lead: str) -> dict:
    """An answer written for a run that stops short of "met", checked like a finished one: unprinted figures rewritten out,
    claims checked, the quoted review removed, and the final text judged. Used after too many refused finishes and at the
    time limit or "answer now" (31 December 2026: the second path ran none of these)."""
    text = _without_unverified(ctx, brain, f"composeloopfix:{tag}:{i}", goal, history, memo, context, text, today) or text
    text, wrong = _checked_gap_answer(ctx, brain, tag, i, goal, history, memo, context, text)
    cleaned = _without_review_talk(text, refused)
    if cleaned != text:      # the checks speak for the text the person gets
        text, wrong = cleaned, _gap_answer_claims(cleaned, history, goal)
    return _judged_rewrite(ctx, brain, tag, i, goal, history, memo, context, text, wrong, forecast_today, today, lead)


FLAGGED_FIXES = ("A check found these statements unsupported by what the research gathered. Correct each from the evidence, or "
                 "leave it out. The check can be wrong: keep a statement the evidence does show. Do not mention this check:")


def _rewritten_for_flags(ctx: Ctx, brain: Any, tag: str, i: int, goal: str, history: list[dict], memo: Memo, context: str,
                         text: str, wrong: list[dict], found: dict, today: str | None) -> tuple[str, list[dict]] | None:
    """The answer written once more where the claim check flagged a stated figure; None keeps the text as it is.

    Motivation (panel round 20270101-010427, AURATE): the check flagged a band no forecast had returned, nothing rewrote the
    answer, and it reached the person with it. A rewrite is taken only when it keeps at least half the text and adds no
    failed check and no figure that no call printed."""
    flagged = [str(f.get("detail") or "") for f in found.get("findings") or []
               if f.get("kind") == "claim" and re.search(r"\d", str(f.get("quote") or ""))]
    if not flagged:
        return None
    rewritten = _compose(ctx, brain, f"flaggedfix:{tag}:{i}", goal, history, memo, context, text,
                         fixes=FLAGGED_FIXES + "\n" + "\n".join(f"- {' '.join(d.split())[:400]}" for d in flagged[:6]))
    if rewritten is None or not rewritten.strip():
        return None
    new = contracts.finishing_sentences(rewritten, history)
    new_wrong = _gap_answer_claims(new, history, goal)
    if (len(new) < 0.5 * len(text) or len(new_wrong) > len(wrong)
            or not set(_untraced(ctx, new, history, goal, today)) <= set(_untraced(ctx, text, history, goal, today))):
        return None
    return new, new_wrong


def _judged_rewrite(ctx: Ctx, brain: Any, tag: str, i: int, goal: str, history: list[dict], memo: Memo, context: str,
                    text: str, wrong: list[dict], forecast_today: str | None, today: str | None, lead: str) -> dict:
    """The outcome of an answer written after too many refused finishes: the evaluator reads the text the person gets.

    Motivation: panel rounds of 30 and 31 December 2026. All 23 such answers were rewritten after the evaluator judged a draft
    and the rewrite was never judged, so the stated gap described the draft. Logic: one more verdict on the final text. It is
    verified only when that verdict is "met" and the checks a finished answer passes hold too."""
    # Earlier drafts and verdicts are left out: the judge of the EPL answer gave one of its own old refusals as the gap
    # (panel round 20261231-221815). Owner, 1 January 2027.
    judged = _without_own_words([h for h in history if not h.get("review")])
    memo = _memo_without_verdicts(memo)
    key, found = f"final:{tag}:{i}", None
    if claim_check.enabled():
        found = claim_check.run(ctx, brain, key, goal, text, _evidence_block(_without_own_words(judged), memo))
        if again := _rewritten_for_flags(ctx, brain, tag, i, goal, history, memo, context, text, wrong, found, today):
            (text, wrong), key, found = again, f"flagged:{tag}:{i}", None
    settled_map, notes = judge_facts(text, history, goal, today, pages=_web_evidence(ctx))
    settled_map = settled_map if evaluator_reads_settled() else {}
    parts = [context, advice_block(notes),
             SETTLED_HEADER + "\n" + "\n".join(f"- {k}: {v}" for k, v in settled_map.items()) if settled_map else "",
             "Written answer to judge:\n" + text.strip()]
    judge_context = "\n\n".join(x for x in parts if x)
    verdict = ctx.step(f"evalfinal:{tag}:{i}", lambda c: _judge_finish(c, brain, goal, judged, memo, judge_context,
                                                                      eval_schema_for(), key, 0, answer=text, checked=found))
    verdict, _ = drop_settled_gaps(verdict, set(settled_map))
    out = {"status": "partial", "iterations": i + 1, "answer": text, "evidence": history}
    unsupported = contracts.summarise(wrong) if wrong else ""
    if verdict["verdict"] != "met":
        out["reason"] = lead + str(verdict.get("reason") or "")
        if left := _untraced(ctx, text, history, goal, today):
            out["unverified"] = left
        if wrong:
            out["reason"] += " The answer still states something the analysis output does not support: " + unsupported
            out["contract_failures"] = [c["name"] for c in wrong]
        return out
    if wrong:
        return {**out, "reason": "This answer states something the analysis output does not support: " + unsupported,
                "contract_failures": [c["name"] for c in wrong]}
    gate = horizon_checks(goal, history, forecast_today) + prediction_quality.prediction_checks(history, goal, text)
    _record_check_errors(ctx, gate)
    blocked = contracts.blocking(contracts.check_evidence(_gated_history(history, 0), run_root=SANDBOX_ROOT) + gate)
    if blocked:
        return {**out, "reason": "This answer did not pass every required check: " + contracts.summarise(blocked),
                "contract_failures": [c["name"] for c in blocked]}
    if bad := _untraced(ctx, text, history, goal, today):
        return {**out, "reason": UNVERIFIED_REASON, "unverified": bad}
    return {"status": "met", "iterations": i + 1, "answer": text, "evidence": history}


STATED_FIXES = frozenset({"combination_stated", "calibration_stated", "risk_stated", "members_stated", "scenarios_traced",
                          "league_backtest_stated"})
MECHANICAL_FIXES = frozenset({"answer_causes_cited", "answer_flat_claim_after_tilt", "answer_band_matches_pack",
                             "market_stated", "answer_team_probability", "answer_ranges_match_pack",
                             "answer_market_range_matches_benchmark", "answer_table_matches_data",
                             "answer_current_rate", "answer_scan_consistent", "combination_claims",
                             "answer_band_coverage_matches_report", "answer_sports_settings_match",
                             "answer_market_price", "driver_claims_match_scan", "risk_readings_match",
                             "release_figures_match_calendar"}) | STATED_FIXES


def _mechanical_pass(text: str, history: list[dict], claims: list[dict], goal: str) -> tuple[str, list[dict]]:
    """The answer after the fixes stored data alone gives for the claims still blocking it, and the claims that remain."""
    if claims and {c["name"] for c in claims} & MECHANICAL_FIXES:
        text = _mechanical_fixes(text, history, claims)
        claims = contracts.blocking(contracts.check_answer(text, history, run_root=SANDBOX_ROOT, goal=goal))
    return text, claims


def _mechanical_fixes(text: str, history: list[dict], claims: list[dict]) -> str:
    """The answer with the fixes that follow from stored data alone applied: uncited causes dropped, and a moving centre
    line called flat described by its first and last values."""
    names = {c["name"] for c in claims}
    history = contracts.with_pack(history)
    if "answer_causes_cited" in names:
        text = grounding.drop_uncited_causes(text)
    if "answer_flat_claim_after_tilt" in names:
        text = contracts.replace_flat_claims(text, history)
    if "answer_ranges_match_pack" in names:
        text = prediction_quality.fix_named_ranges(text, history)
    if "answer_market_range_matches_benchmark" in names:
        text = prediction_quality.fix_market_ranges(text, history)
    if "answer_current_rate" in names:
        text = prediction_quality.fix_current_rate(text, history)
    if "answer_scan_consistent" in names:
        text = contracts.fix_scan_denials(text, history, SANDBOX_ROOT)
        text = contracts.fix_invented_scan_categories(text, history, SANDBOX_ROOT)
    if "answer_market_price" in names:
        text = contracts.fix_market_quotes(text, history)
    if "answer_band_coverage_matches_report" in names:
        text = contracts.fix_delivered_band_coverage(text, history)
    if "answer_sports_settings_match" in names:
        text = contracts.fix_sports_settings(text, history)
    if "combination_claims" in names:
        text = prediction_quality.drop_combination_claims(text, history)
    if "driver_claims_match_scan" in names:
        text = driver_quality.fix_driver_test_claims(text, history)
    if "risk_readings_match" in names:
        text = driver_quality.fix_risk_readings(text, history)
    if "release_figures_match_calendar" in names:
        text = driver_quality.fix_release_figures(text, history)
    if "answer_band_matches_pack" in names:
        text = prediction_quality.replace_band(text, history)
    if "market_stated" in names:
        text = prediction_quality.add_market_sentence(text, history)
    if names & {"answer_team_probability", "answer_table_matches_data"}:
        from prophet_agent.runtime import league_table
        text = league_table.strip_team_tables(text, history)
    if names & STATED_FIXES:
        text = prediction_quality.add_stated_sentences(text, history, names & STATED_FIXES)
    return text


DATE_TEXT = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:\s+\d{4})?"
                       r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:,?\s+\d{4})?", re.I)
# Any heading level, with or without a colon or bold (audit 2026-11-22, item 8): "### Outside context:", "**Outside context**".
OUTSIDE_HEAD = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?[ \t]*outside context[ \t]*(?:\*\*)?[ \t]*:?[ \t]*$", re.I | re.M)
BULLET = re.compile(r"^[ \t]*[-*\u2022][ \t]+\S")
SECTION_END = re.compile(r"^(?:#{1,6}[ \t]+\S|\*\*[^*\n]+\*\*[ \t]*:?[ \t]*$)", re.M)


def _record_check_errors(ctx: Ctx | None, checks: list[dict]) -> None:
    """Write each check that raised as one check.error event per check and message (a replay writes nothing new). Never
    raises: the record is a side effect, and the finish goes on without it."""
    if ctx is None:
        return
    for c in checks:
        if isinstance(c, dict) and c.get("name") == "check_error":
            try:
                ctx.store.append_event_once(ctx.mission_id, "check.error",
                                            {"check": c.get("check"), "detail": c.get("detail")}, key="detail")
            except Exception:              # noqa: BLE001 - the record is a side effect, never a reason to lose a finish
                pass


WEB_TOOLS_READ = ("web_research", "web_fetch")


def web_passages(results: Any) -> list[str]:
    """The page passages in stored web_research and web_fetch results (their full ledger results, not the planner's view).
    Shared by the goal loop and the panel corpus, so a kept mission is checked against the same text as the live finish."""
    texts: list[str] = []
    for res in results:
        if not isinstance(res, dict):
            continue
        for src in res.get("sources") or []:
            if isinstance(src, dict):
                texts.extend(str(p.get("text", "")) for p in src.get("passages") or [] if isinstance(p, dict))
        if isinstance(res.get("text"), str):
            texts.append(res["text"])
    return texts


def web_sources_item(texts: list[str]) -> list[dict]:
    return [{"kind": "tool", "tool": "web_sources", "args": {}, "result": {"passages": texts}}] if texts else []


def _web_evidence(ctx: Ctx) -> list[dict]:
    """The passages of every page the mission read, as one evidence item for grounding (the loop's history holds only the
    planner's clipped view, and compaction may have folded it away)."""
    return web_sources_item(web_passages(r for tool in WEB_TOOLS_READ for r in ctx.store.tool_results(ctx.mission_id, tool)))


def _check_outside(ctx: Ctx, answer: str) -> tuple[str, list[str]]:
    """Removes lines of the answer's Outside context section whose figures appear in no fetched web passage, and says so.
    Live, an answer cited "IMF: EUR/JPY 162.34", a number from the agent's own analysis that no source contained, and
    attributed an inventory figure to a site whose passage credited someone else. Dates are not figures. Returns the
    answer and the figures removed."""
    m = OUTSIDE_HEAD.search(answer or "")
    if not m:
        return answer, []
    from prophet_agent.research.passages import verify_figures
    sources: list = []
    fetched: list[dict] = []
    for tool in ("web_research", "web_fetch", "web_search", "download_web_data"):
        for res in ctx.store.tool_results(ctx.mission_id, tool):
            if isinstance(res, dict):
                fetched.append({"kind": "tool", "tool": tool, "result": res})
                if tool == "download_web_data":
                    continue
                sources.extend(res.get("sources") or res.get("hits") or [])
                if isinstance(res.get("text"), str):
                    sources.append({"text": res["text"]})
    nxt = SECTION_END.search(answer[m.end():])
    end = m.end() + nxt.start() if nxt else len(answer)
    kept, removed, dropped = [], [], 0
    texts = grounding._source_texts(fetched)
    for line in answer[m.end():end].splitlines():
        if BULLET.match(line) and not grounding.quote_found(line, texts):
            # Round 10 (GISTEMP): "ENSO-neutral conditions expected", where the cited CPC passage says a strong El Nino is
            # likely. A claim with no figure passed every check. Composer v7 asks for an exact quote of the passage on each
            # line; a line whose quote is missing or not in the cited site's text is left out.
            removed.append("(quote)")
            dropped += 1
            continue
        bad = verify_figures(DATE_TEXT.sub(" ", line), sources) if line.strip() else []
        # Round 10 (CPI): "(philadelphiafed.org, latest Q4 2026) ... 2.5-2.7%" passed because 2.5 and 2.7 were printed in
        # another source. A line that cites a domain is checked against what that domain returned.
        bad = bad + [b for b in (grounding.source_bound_mismatches(line, fetched) if line.strip() else []) if b not in bad]
        if bad:
            removed.extend(b for b in bad if b not in removed)
            dropped += 1
        else:
            kept.append(line)
    if not removed:
        return answer, []
    body = "\n".join(kept).rstrip()
    # The note gives the count, not the figures: listing them put unsourced numbers back into the answer, and the grounding
    # check then flagged its own note (live EUR/JPY round 6). The figures stay in the result's outside_removed.
    body += (f"\n\n_{dropped} outside claim(s) were left out because their figures or quotes were not found in the pages "
             "that were read._\n")
    return answer[:m.end()] + body + ("\n" + answer[end:] if end < len(answer) else ""), removed


OUTSIDE_MAX_AGE_DAYS = 548    # outside context is about current conditions: a page dated more than 18 months before today is not
_HEAD_DATE = re.compile(r"\b((?:19|20)\d{2}-\d{2}-\d{2})\b")


def drop_stale_outside(answer: str, today: str | None) -> tuple[str, int]:
    """The answer with outside-context lines removed whose cited page is dated more than OUTSIDE_MAX_AGE_DAYS before today
    (or after today), and the count removed.

    Motivation (round 20261129-150148, VNUNEMP): the outside context of a Vietnam unemployment forecast held an ECB page of
    2020-01-08 on when its press releases are published. Logic: a bullet in the Outside context section is dropped when the
    first date in its source label (the text before the first colon) is too old or lies after today. Its own commentary is
    not read for phrases (2026-12-23): "no monthly figures" or "not a labour market indicator" is the judge's reading of the
    page, and a line the judge kept stays. The answer says how many were left out and why."""
    from datetime import date as _date
    m = OUTSIDE_HEAD.search(answer or "")
    if not m:
        return answer, 0
    try:
        now = _date.fromisoformat(str(today)[:10]) if today else None
    except ValueError:
        now = None
    nxt = SECTION_END.search(answer[m.end():])
    end = m.end() + nxt.start() if nxt else len(answer)
    kept, dropped = [], 0
    for line in answer[m.end():end].splitlines():
        if BULLET.match(line):
            head = line.split(":", 1)[0] if ":" in line else line
            dated = _HEAD_DATE.search(head)
            stale = False
            if dated and now:
                try:
                    age = (now - _date.fromisoformat(dated.group(1))).days
                    # Round 20261130-232113 (EPL): items dated 2026-12-19 to 2026-12-30 in an answer written on 2026-11-30. A page
                    # cannot be dated after today; the date is misread or the page is not what its label says.
                    stale = age > OUTSIDE_MAX_AGE_DAYS or age < -1
                except ValueError:
                    stale = False
            if stale:
                dropped += 1
                continue
        kept.append(line)
    if not dropped:
        return answer, 0
    body = "\n".join(kept).rstrip()
    body += (f"\n\n_{dropped} outside item(s) were left out as dated more than 18 months before today or after today._\n")
    return answer[:m.end()] + body + ("\n" + answer[end:] if end < len(answer) else ""), dropped


def goal_program(goal: str, tools: dict[str, Tool], brain: Brain, cfg: GoalConfig | None = None,
                 context: str = "") -> Callable[[Ctx], dict]:
    base = cfg or GoalConfig()

    def program(ctx: Ctx) -> dict:
        try:
            return attempt(ctx)
        except (ReplayDiverged, SessionConflict) as exc:
            # The loop changed since these steps were stored. The evidence still stands, so the mission carries on from it.
            made = carry.mark(ctx.store, ctx.mission_id, base.segment * base.max_iterations, BRANCH_BLOCK)
            if made is None:
                raise
            log.warning("mission %s carries on from its stored evidence: %s", ctx.mission_id[:8], exc)
            ctx.store.set_budget(ctx.mission_id, {**ctx.store.mission(ctx.mission_id)["budget"], "carry": made})
            ctx.store.append_event(ctx.mission_id, "mission.carried", {"after_step": made["idx"]})
        return attempt(Ctx(ctx.rt, ctx.mission_id))

    def attempt(ctx: Ctx) -> dict:
        history: list[dict] = []
        cfg, first = base, 0             # first: the ledger position of the contracts step of this run
        if carried := (ctx.store.mission(ctx.mission_id)["budget"] or {}).get("carry"):
            history = carry.history(ctx.store, ctx.mission_id, carried,
                                    lambda read: partial_report(read, "its report was not stored"))
            ctx.step_idx, first = int(carried["idx"]), int(carried["idx"]) + 1
            cfg = replace(base, start=int(carried["start"]), plan_first=False)
        bind = getattr(brain, "bind", None)
        if bind is not None:
            # A provider that is busy is waited out inside a step. The checkpoint lets that wait feel a cancel or a spent
            # time allowance (and keeps the lease alive); the note tells the person plainly that the wait is happening.
            last_note = [0.0]

            def note(info: dict) -> None:
                if time.time() - last_note[0] >= 20.0:
                    last_note[0] = time.time()
                    ctx.store.append_event(ctx.mission_id, "provider.waiting", info)

            bind(ctx._guard_time, note, ctx.seconds_left)
        if hasattr(brain, "on_text"):
            def show(text: str) -> None:
                ctx.store.set_draft(ctx.mission_id, text)

            brain.on_text = show
            show("")                       # a draft left by a crashed run is not the answer of this run
        # Tools the person turned off for this answer are not offered to the planner at all (the runner also refuses a call
        # to one, for any path that still reaches it). A copy, so the caller's dictionary is not changed.
        from prophet_agent.runtime.runner import denied_tools as _denied
        off = _denied(ctx.store, ctx.mission_id)
        offered = {k: v for k, v in tools.items() if k not in off} if off else tools
        # A separate name: assigning to "context" here would make it local to this function and fail to read it above.
        run_context = _approved_plan_context(ctx, brain, goal, offered, context) if cfg.plan_first and cfg.depth == 0 else context
        try:
            result = _run(ctx, brain, goal, offered, cfg, run_context, history)
        except BudgetExceeded:
            _close_main(ctx, "checkpoint")
            raise
        except Cancelled:
            _close_main(ctx, "cancelled")
            raise
        except OutcomeUnknown:
            _close_main(ctx, "outcome_unknown")
            raise
        except (Paused, LeaseLost):
            raise                       # waiting for the person, or another runtime owns the lead now: it stays running
        except (ReplayDiverged, SessionConflict):
            raise                       # program() above decides: carry on from the stored evidence, or fail
        except Exception:
            _close_main(ctx, "failed")
            raise
        from prophet_agent.runtime.capabilities import pending_tools
        pending = pending_tools(list(cfg.selections), history)
        if pending and result.get("status") == "met":
            result = {**result, "status": "partial", "pending_tools": pending,
                      "reason": "selected tools have not run: " + ", ".join(pending)}
        _close_main(ctx, result.get("status"))      # after the final status is decided (Mission 17 review)
        # Outside claims are checked against the pages first (lines whose figures no page holds are removed), then the whole
        # answer is grounded against the analysis evidence plus the text of the pages that were read.
        stored = ctx.store.step_output(ctx.mission_id, first)     # the contracts step ({"v": ...}): the run's stored date
        brief = stored.get("v") if isinstance(stored, dict) else None
        if isinstance(result.get("answer"), str):
            checked, removed = _check_outside(ctx, result["answer"])
            if removed:
                result = {**result, "answer": checked, "outside_removed": removed}
            pruned, n_stale = drop_stale_outside(result["answer"], brief.get("today") if isinstance(brief, dict) else None)
            if n_stale:
                result = {**result, "answer": pruned}
        from prophet_agent.runtime import league_table
        if isinstance(result.get("answer"), str) and league_table.table_markdown(history):
            # Round 20261129-185831 (EPL): the composer typed an observed table with clubs not in this season and a
            # simulated one for clubs it never saw; the code tables below hold both, so typed team tables go before grounding.
            result = {**result, "answer": league_table.strip_team_tables(result["answer"], history)}
        if isinstance(result.get("answer"), str):
            # Round 20261130-163155 (GOLD): "(lifting the centre from ~$4,556 to $4,670)" was the composer's own subtraction.
            result = {**result, "answer": prediction_quality.drop_derived_lift(result["answer"], history)}
        if isinstance(result.get("answer"), str):
            # Live GPR 4f08ce3b (2026-12-28): the written answer copied the planner's evidence dump.
            result = {**result, "answer": strip_planner_notes(result["answer"])}
        from prophet_agent.runtime import monthly_path as _mp
        if isinstance(result.get("answer"), str) and _mp.derived_markdown(history, goal):
            # Round 20261130-153905 (VNUNEMP): a monthly table typed by the composer carried figures the pack does not hold;
            # the code-written monthly path below is the one table of months.
            result = {**result, "answer": _mp.strip_month_tables(result["answer"])}
        result = _ground_result(result, history + _web_evidence(ctx), goal,
                                brief.get("today") if isinstance(brief, dict) else None)
        model_text = result.get("answer") if isinstance(result.get("answer"), str) else ""   # before code adds its blocks
        # A horizon the plan did not use is a note the answer carries, whatever the status: a partial answer names it too.
        hz_note = horizon_note(goal, history, brief.get("today") if isinstance(brief, dict) else None, for_person=True)
        if hz_note and isinstance(result.get("answer"), str) and result["answer"].strip() and hz_note not in result["answer"]:
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + hz_note}
        from prophet_agent.runtime import league_table
        season = league_table.table_markdown(history)
        if season and isinstance(result.get("answer"), str) and result["answer"].strip() and league_table.HEADER not in result["answer"]:
            # Written by code from the stored simulation, after grounding (audit of round 20261128-173823, EPL).
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + season}
        from prophet_agent.runtime import monthly_path
        months = monthly_path.derived_markdown(history, goal)
        if months and isinstance(result.get("answer"), str) and result["answer"].strip() and monthly_path.HEADER not in result["answer"]:
            # Written by code from the delivered quarterly pack, after grounding (round 20261130-111357, VNUNEMP).
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + months}
        from prophet_agent.runtime import scan_table
        scan_block = scan_table.table_markdown(history)
        if scan_block and isinstance(result.get("answer"), str) and result["answer"].strip() and scan_table.HEADER not in result["answer"]:
            # Written by code from the stored scan, after grounding (live round 20261130-163155, GOLD): the scan's verdicts
            # never reached the answer, which called the same drivers "not retrieved".
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + scan_block}
        try:
            # M11-8: the scenario-weighted forecast is written beside the unadjusted pack, to be scored when outcomes exist.
            import datetime as _dt
            from prophet_agent import events as _events
            from prophet_agent.research import driver_families as _dfam
            from prophet_agent.runtime import overlay_record
            _tk = _events.target_of(_dfam.detect(goal or ""), _dfam.place_of(goal))
            _today = brief.get("today") if isinstance(brief, dict) and brief.get("today") else _dt.date.today().isoformat()
            if _tk:
                overlay_record.record(history, _tk, _today)
            # Every delivered forecast is recorded, not only the panel's topics, with the source it can be scored against.
            from prophet_agent.runtime import track_record
            track_record.record_mission(history, mission_id=ctx.mission_id, today=_today, target=_tk)
            from prophet_agent.runtime import outcome_record
            outcome_record.record(history, _today)
        except Exception:                 # noqa: BLE001 - the record is a side effect, never a reason to lose an answer
            pass
        if isinstance(result.get("answer"), str) and result["answer"].strip():
            # Round 20261209-093233 (EPL 6992a2ab): padding rows and a malformed row in the driver table, tidied from the text alone.
            result = {**result, "answer": driver_quality.tidy_driver_tables(result["answer"])}
            # Round 20261214-172927 (SPX): tidy dropped the driver row that carried the VIX implied volatility (the only place the
            # answer stated it) after the checks had passed, so the delivered answer failed market_stated. The check is run again
            # on the text that is returned, and the market sentence is restored when it no longer states the market's figures.
            restored = prediction_quality.add_market_sentence(result["answer"], history)
            if restored != result["answer"]:
                result = {**result, "answer": restored}
        from prophet_agent.runtime import market_block
        mkt_block = market_block.table_markdown(history)
        if mkt_block and isinstance(result.get("answer"), str) and result["answer"].strip() and market_block.HEADER not in result["answer"]:
            # Written by code from the stored market reads, after grounding (Mission 11): the decision, recession and title
            # prices the answer would otherwise type.
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + mkt_block}
        view = driver_quality.view_block(history, goal)
        if view and isinstance(result.get("answer"), str) and result["answer"].strip() and driver_quality.HEADER not in result["answer"]:
            # Written by code from the stored reads, after grounding (Mission 19): the evidence grade of each driver family, the
            # outside view and the dated events that would change the view.
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + view}
        trust = contracts.trust_statement(history)
        if trust and isinstance(result.get("answer"), str) and result["answer"].strip() and "Accuracy check (computed" not in result["answer"]:
            # Written by code from the stored backtest, after grounding: the figures in it are the ledger's own.
            result = {**result, "answer": result["answer"].rstrip() + "\n\n" + trust, "trust": contracts.trust_facts(history)}
        if cfg.depth == 0 and isinstance(result.get("answer"), str) and result["answer"].strip() \
                and _wants_forecast(goal, ctx.store.step_named(ctx.mission_id, "research_plan") or {}):
            # Owner, 2026-12-31: a forecast answered without TimesFM says so.
            unrun = answer_facts.timesfm_not_run(history)
            if unrun and unrun not in result["answer"]:
                result = {**result, "answer": result["answer"].rstrip() + "\n\n" + unrun}
            # Owner, 2026-12-31: so does a stated range that no forecast or backtest tool returned.
            loose = answer_facts.untooled_ranges(model_text, history)
            if loose and loose not in result["answer"]:
                result = {**result, "answer": result["answer"].rstrip() + "\n\n" + loose}
        if cfg.depth == 0 and isinstance(result.get("answer"), str) and result["answer"].strip():
            # Owner, 2026-12-31: figures no call printed are named under the answer, since the console shows no mark on them.
            unprinted = answer_facts.unprinted_figures(model_text, result.get("unverified"))
            if unprinted and unprinted not in result["answer"]:
                result = {**result, "answer": result["answer"].rstrip() + "\n\n" + unprinted}
        report = _report_document(ctx, goal, result, history, cfg, brief)
        if report:
            result = {**result, "report": report}
        if cfg.depth == 0 and isinstance(result.get("answer"), str) and result["answer"].strip():
            # Round 20261214-172927 (SPX): the blocking checks ran before the code-written blocks and the tidy were added, so a
            # delivered answer can fail one without anything noticing. The names are recorded on the result for the owner to
            # read; no outcome changes here. Whether they should block is the owner's decision.
            assembly = sorted({c["name"] for c in contracts.blocking(prediction_quality.prediction_checks(history, goal, result["answer"]))})
            if assembly:
                result = {**result, "assembly_failures": assembly}
        show = getattr(brain, "on_text", None)
        final = result.get("answer")
        if callable(show) and isinstance(final, str) and final:
            show(final)                    # the notes added after the model finished are in the text the person sees
        return {**result, "stop_reason": STOP_REASONS.get(result.get("status", ""), "unknown")}

    return program


REPORT_TOOLS = ("forecast_report", "scenario_forecast", "simulate_season")   # a forecast deliverable the report is built on
OUTLOOK_TOOLS = (*REPORT_TOOLS, "timesfm_forecast", "forecast")              # a result that holds future values


def _report_document(ctx: Ctx, goal: str, result: dict, history: list[dict], cfg: GoalConfig, brief: Any) -> dict | None:
    """The mission report (report.docx and report.pdf), written once the answer is final, as a ledger step and a tool
    call, so a resumed run returns the stored files and the files panel lists them. Only for the lead, only when the
    mission built a forecast deliverable, and never at the cost of the answer: a failed build leaves the answer as it is."""
    if not cfg.report_document or cfg.depth > 0 or result.get("status") not in ("met", "partial"):
        return None
    if not isinstance(result.get("answer"), str) or not result["answer"].strip():
        return None
    if not any(isinstance(h, dict) and h.get("kind") == "tool" and h.get("tool") in REPORT_TOOLS and "error" not in h
               for h in history):
        return None
    from prophet_agent.artifacts.report_content import build_model
    from prophet_agent.tools.report_document_tool import report_document_tool
    import datetime as _dt
    today = brief.get("today") if isinstance(brief, dict) and brief.get("today") else _dt.date.today().isoformat()

    def make(c: Ctx) -> dict:
        model, images = build_model(goal, result, history, today=str(today), mission_id=c.mission_id,
                                    sandbox_root=SANDBOX_ROOT)
        try:
            out = c.call(report_document_tool(), {"model": model, "images": {k: str(v) for k, v in images.items()}})
        except (BudgetExceeded, Cancelled, Paused, LeaseLost, OutcomeUnknown):
            raise
        except Exception as exc:  # noqa: BLE001 - the report is a deliverable beside the answer, never a reason to lose it
            return {"error": redact(str(exc))[:400]}
        return {"run_id": out.get("run_id"), "files": [f.get("path") for f in out.get("files") or []],
                "sections": out.get("sections") or []}

    try:
        got = ctx.step("report_document", make)
    except (BudgetExceeded, Cancelled, Paused, LeaseLost, OutcomeUnknown):
        raise
    except Exception:  # noqa: BLE001 - see above
        return None
    return got if isinstance(got, dict) else None


UNVERIFIED_REASON = "Some figures in this answer could not be matched to the analysis output."


def _ground_result(result: dict, history: list[dict], goal: str, today: str | None = None) -> dict:
    """Every exit path is checked, not only the "met" one: a stalled, budget-capped or impossible answer carries
    figures too. Figures that the evidence does not support are listed on the result. A "met" result that fails the
    check is downgraded to partial, so it is never presented as fully grounded. An image the answer names that no run made
    is a failed check on every exit path too."""
    out = result
    named = contracts.check_answer_files(result.get("answer"), history)
    if named is not None and not named["ok"]:
        failures = list(result.get("contract_failures") or [])
        out = {**result, "contract_failures": failures + [named["name"]] if named["name"] not in failures else failures}
        if out.get("status") == "met":
            out["status"] = "partial"
            out["reason"] = "This answer states something the analysis output does not support: " + contracts.summarise([named])
    bad: list[str] = []
    # A reason written by the contract check quotes the saved scan's own dates and counts (the scan file, not a tool
    # output the lead printed): those are the check's figures, not the answer's, so only the answer is read then.
    texts = (result.get("answer") or "",) if out.get("contract_failures") else (result.get("answer") or "", result.get("reason") or "")
    for text in texts:
        for token in unverified(text, history, goal, today):
            if token not in bad:
                bad.append(token)
    if not bad:
        if (out.get("status") == "partial" and out.get("unverified") and out.get("reason") == UNVERIFIED_REASON
                and not out.get("contract_failures") and not out.get("pending_tools") and (out.get("answer") or "").strip()):
            # Round 20261211-081915 (GOLD): the loop held the answer back for one figure, "$5,500" in an outside-context line;
            # the outside check after the loop then removed that line (the page said $5,598). Nothing in the delivered answer
            # was unsupported, but the stale list kept it partial. The loop returns this status only for figures, after the
            # evaluator said met, so with no figure left unsupported the answer is the one the loop would have passed.
            out = {k: v for k, v in out.items() if k not in ("unverified", "reason")}
            out["status"] = "met"
        return out
    out = {**out, "unverified": bad}
    if out.get("status") == "met":
        out["status"] = "partial"
        out["reason"] = UNVERIFIED_REASON
    return out


MIN_CALL_S = 45.0   # seconds of the segment's allowance below which no model call starts: it is a checkpoint instead
DRAFT_FLUSH_S = 0.08  # shortest gap between two updates of the text the person is watching
DRAFT_FLUSH_CHARS = 48


class NimBrain:
    """Adapter from the goal loop to the NIM transport. Output is schema-bound and parsed here."""

    def __init__(self, client: Any, models: list[str] | None = None, *, thinking: bool = False,
                 max_tokens: int = PLAN_TOKENS, write_tokens: int = 3000):
        self.write_tokens = write_tokens
        self.client = client
        self.models = models
        self.thinking = thinking
        self.max_tokens = max_tokens
        self.checkpoint: Callable[[], None] | None = None
        self.on_wait: Callable[[dict], None] | None = None
        self.remaining: Callable[[], float | None] | None = None
        # Set by the goal program. Called with the full visible answer so far, only while reveal() is active.
        self.on_text: Callable[[str], None] | None = None
        self._reveal = False
        self.after_repeat = False

    @contextlib.contextmanager
    def reveal(self):
        """Let write() pass arriving text to on_text. Planner calls stay buffered: they use decide(), not write()."""
        self._reveal = True
        try:
            yield
        finally:
            self._reveal = False

    def bind(self, checkpoint: Callable[[], None] | None, on_wait: Callable[[dict], None] | None = None,
             remaining: Callable[[], float | None] | None = None) -> None:
        """Let a provider wait be stopped (cancel, spent time allowance) and reported. Called by the goal program. ``remaining``
        gives the segment's seconds left, so one model call cannot run past the allowance (round 4, A5-06)."""
        self.checkpoint, self.on_wait, self.remaining = checkpoint, on_wait, remaining

    def _extra(self) -> dict:
        extra: dict = {}
        if self.checkpoint is not None:
            extra["checkpoint"] = self.checkpoint
        if self.on_wait is not None:
            extra["on_wait"] = self.on_wait
        if self.remaining is not None and (left := self.remaining()) is not None:
            if left < MIN_CALL_S:
                # Live electricity rep4 (2026-11-23): a planner call started with 1 s of the 900 s allowance left, ran out at
                # once, and the provider's "budget spent" failed the whole mission after 49 delegated calls. Too little time
                # for a call is the allowance being spent: a checkpoint the person continues, with every step kept.
                raise BudgetExceeded("max_seconds")
            extra["budget_s"] = min(BUDGET_S, float(left))
        return extra

    def _last_error(self) -> str:
        import sys
        return str(sys.exc_info()[1] or "the model service gave no usable answer")

    def _models(self) -> list:
        models = list(self.models or getattr(self.client, "chain", None) or DEFAULT_CHAIN)
        if self.after_repeat and len(models) > 1:
            return models[1:] + models[:1]
        return models

    def _guarded(self, fn: Callable[[dict], Any]) -> Any:
        extra = self._extra()
        try:
            return fn(extra)
        except NotConfigured:
            raise                       # no key or provider: continuing cannot help, so the mission fails and says why
        except Exhausted:
            # A call cut short by the segment's allowance (not by the provider's own budget) ran out of the person's time,
            # not of models: that is a checkpoint too.
            if extra.get("budget_s", BUDGET_S) < BUDGET_S and (self.remaining() or 0.0) < MIN_CALL_S:
                raise BudgetExceeded("max_seconds") from None
            raise BudgetExceeded("model_service", redact(str(self._last_error()))) from None
        except NimError as exc:
            # Live electricity rep7 (2026-11-23): "nim stream cut 4 times" inside one analyst failed the whole mission after
            # 64 calls. A provider failure is not the analysis failing: it is a checkpoint. Nothing after the failed call was
            # stored, so a continued run replays the stored steps and retries that call; the service continues on its own
            # up to its auto_continue limit, then the person decides.
            raise BudgetExceeded("model_service", redact(str(exc))) from None

    def _complete(self, messages: list[dict], **kw: Any) -> Any:
        def run(extra: dict) -> Any:
            return self.client.complete(self._models(), messages, **kw, **extra)
        return self._guarded(run)

    def _stream_text(self, messages: list[dict], extra: dict) -> str:
        """Read a free-text stream and hand the visible text to on_text as it grows. Returns the finished text."""
        parts: list[str] = []
        shown, last = "", 0.0
        reply = None
        for kind, value in self.client.stream(self._models(), messages, thinking=False, max_tokens=self.write_tokens, **extra):
            if kind == "delta":
                parts.append(value)
                visible = preview_text("".join(parts))
                now = time.monotonic()
                if not visible or visible == shown:
                    continue
                if shown and now - last < DRAFT_FLUSH_S and len(visible) - len(shown) < DRAFT_FLUSH_CHARS:
                    continue
                self.on_text(visible)
                shown, last = visible, now
            elif kind == "done":
                reply = value
        if reply is None:
            raise NimError("stream ended without an answer")
        if reply.text != shown:
            self.on_text(reply.text)
        return reply.text

    def write(self, messages: list[dict]) -> str:
        """Free text, no schema, so Markdown keeps its line breaks (a schema-bound string comes back on one line).

        Inside reveal(), the text is passed to on_text as tokens arrive. Outside it, the call waits for the whole reply,
        which is what the memo compaction and every scripted brain do.
        """
        if self._reveal and self.on_text is not None and hasattr(self.client, "stream"):
            return self._guarded(lambda extra: self._stream_text(messages, extra))
        reply = self._complete(messages, thinking=False, max_tokens=self.write_tokens)
        return reply.text

    def decide(self, messages: list[dict], schema: dict, name: str) -> dict:
        try:
            reply = self._complete(messages, thinking=self.thinking, max_tokens=self.max_tokens, schema=schema, schema_name=name)
            return json.loads(reply.text)
        finally:
            self.after_repeat = False
