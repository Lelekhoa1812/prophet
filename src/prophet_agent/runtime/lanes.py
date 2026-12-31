"""Research lanes: up to 50 sub-agents working one mission at once, each with its own brief, loop and context, talking through a
shared board.

Motivation vs Logic
Motivation: the owner asked (2026-11-27) for a research mission to run as many lanes as a hard problem needs, not one
orchestration lane with at most four helpers per step. Published practice (Anthropic's multi-agent research system, 2025)
scales effort with the question: one agent and 3 to 10 calls for a fact, 2 to 4 sub-agents for a comparison, more than 10 for
broad research; its reported failures were too many sub-agents for simple questions, lanes duplicating each other, and vague
briefs. Its lead also waits for its workers, which this module keeps: the lead plans the fan-out, the lanes work, and the
lead reads a digest and the board when they finish.
Logic:
- A plan with action ``lanes`` lists up to MAX_LANES briefs. Each lane is a depth-1 loop (``goal._one_agent``) with its own
  history, memo, notes and tool list, on its own block of ledger steps (LANE_STRIDE numbers each), so concurrent lanes keep a
  replay-stable order and a resumed run reads every finished step back.
- Lanes run on a bounded pool (``workers``, default DEFAULT_WORKERS). The model client paces calls per key, so the pool bounds
  how many loops compete for it, not how many lanes there are; queued lanes start as others finish.
- The board (store table ``lane_board``) carries messages: a lane posts a finding, a question, an answer or a claim to all
  lanes, to one lane or to the lead. Each lane's loop reads its new messages through a ledger step before it plans
  (``inbox`` in goal._run), so what a lane saw is stored, and a replay sees the same messages. ``claim`` marks a topic as
  taken, the first claim wins, and a lane told a topic is taken works on another (overlap control).
- An identical read-only web call already finished by any lane is answered from that call (``shared_tools``), so twenty
  lanes do not fetch the same page twenty times.
- A lane's end is stored once, at the last number of its block. A lane that failed or ran out of its allowance reports that
  as its result and does not sink the others; only a cancel, a lost lease, an unknown outcome or the mission's own deadline
  stop the fan-out, after every lane has settled.
- The lead gets one ``lanes`` digest (status, findings, figures and files per lane, and the board messages sent to it) and
  each lane's report, which read_observation pages.
"""
from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any, Callable

from prophet_agent.runtime.runner import BudgetExceeded, Cancelled, Ctx, OutcomeUnknown, Paused, ReplayDiverged, Tool
from prophet_agent.runtime import names
from prophet_agent.usage import carry_run
from prophet_agent.runtime.store import LeaseLost
from prophet_agent.tools.arguments import settle

MAX_LANES = 50              # lanes one plan may start
MAX_LANE_AGENTS = 150       # sub-agents of every kind one mission may start, lanes included
DEFAULT_WORKERS = 12        # lanes running at once; the rest wait in order
LANE_STRIDE = 1_900         # ledger step numbers per lane: MAX_LANES * LANE_STRIDE stays inside one BRANCH_BLOCK
LANE_CALLS = 24             # delegated tool calls each lane adds to the part's allowance
MAX_POST = 1_200
MAX_TOPIC = 80
KINDS = ("finding", "question", "answer", "claim", "note")
INBOX_LIMIT = 20            # board messages one inbox step delivers
SHARED = frozenset({"web_search", "web_fetch", "web_research", "find_in_page", "search_open_data"})
_TOPIC_SPACE = re.compile(r"[^a-z0-9]+")


def topic_key(topic: str) -> str:
    return _TOPIC_SPACE.sub(" ", str(topic or "").lower()).strip()[:MAX_TOPIC]


BOARD_DOC = ("The research board shared by the lanes of this mission. action=post with to (all, lead or a lane id), kind "
             "(finding, question, answer, note) and text sends a message; action=claim with a topic marks it as yours (the "
             "first claim wins; when it is taken, cover another angle); action=read with after=<number> lists messages sent to "
             "you and every claimed topic. New messages for you also arrive before each of your steps.")


BOARD_ARGS = {"action", "to", "kind", "text", "topic", "after"}


def board_tool(ctx: Ctx, sender: str, roster: list[str]) -> Tool:
    """The board for one lane (or the lead, sender "lead"): post, read and claim."""
    store, mission = ctx.store, ctx.mission_id
    targets = set(roster) | {"all", "lead"}

    def run(args: dict, key: str) -> dict:
        # A lane signs its message (lane, by, agent); the sender is already known from the run, so the extra word changes nothing.
        # Live SPX d21e5caa: a claim sent `angle` and no `topic`. The neighbouring name is read; an empty topic is still refused.
        if isinstance(args, dict) and not str(args.get("topic") or "").strip() and isinstance(args.get("angle"), str):
            args = {**args, "topic": args["angle"]}
        args = {k: v for k, v in settle(args, BOARD_ARGS).items() if k in BOARD_ARGS}
        action = args.get("action") or "read"
        if action == "read":
            after = args.get("after", 0)
            if isinstance(after, bool) or not isinstance(after, int) or after < 0:
                raise ValueError("after must be a message number (0 or more)")
            msgs = store.board_read(mission, sender, after=after, limit=INBOX_LIMIT)
            claims = store.board_read(mission, None, kinds=("claim",), limit=200)
            return {"messages": msgs, "claimed_topics": [{"topic": c["topic"], "by": c["sender"]} for c in claims]}
        if action == "claim":
            topic = topic_key(args.get("topic", ""))
            if not topic:
                raise ValueError("topic must name what you will cover, for example 'rba minutes 2026'")
            # One transaction in the store: a read followed by a post let two lanes both see the topic free.
            got = store.board_claim(mission, sender, topic, key=key)
            if not got["claimed"]:
                return {"claimed": False, "topic": topic, "by": got["by"],
                        "note": f"{got['by']} already covers this topic; take another angle or read its findings"}
            return {"claimed": True, "topic": topic}
        if action != "post":
            raise ValueError("action must be one of: post, read, claim")
        to = str(args.get("to") or "all").strip()
        if to not in targets:
            raise ValueError(f"to must be all, lead or one of the lanes: {', '.join(sorted(roster))}")
        kind = str(args.get("kind") or "finding").strip()
        if kind not in KINDS:
            raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
        text = args.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("text must say what you found, ask or answer")
        if len(text) > MAX_POST:
            raise ValueError(f"a post is at most {MAX_POST} characters; keep figures with their source ids")
        seq = store.board_post(mission, sender, to, kind, text.strip(), topic=topic_key(args.get("topic", "")), key=key)
        return {"posted": True, "seq": seq, "to": to, "kind": kind}

    return Tool("board", run, idempotent=True, doc=BOARD_DOC, title="Research board", activity="Reading the research board")


def shared_tools(ctx: Ctx, tools: dict[str, Tool]) -> dict[str, Tool]:
    """Read-only web tools that answer an identical call another lane already finished from that call's stored result."""
    out = dict(tools)
    for name in SHARED & set(tools):
        tool = tools[name]

        def run(args: dict, key: str, _tool: Tool = tool) -> Any:
            found = ctx.store.tool_done_elsewhere(ctx.mission_id, _tool.name, args)
            if found is not None and isinstance(found[1], dict):
                return {**found[1], "shared_from_step": found[0],
                        "shared_note": "another lane made this exact call; its result is reused, not fetched again"}
            return _tool.fn(args, key)

        out[name] = replace(tool, fn=run)
    return out


def specs(plan: dict) -> list[dict]:
    keys = ("task", "agent_type", "deliverable", "constraints", "tools", "name", "why", "done_when")   # Mission 17 brief fields
    raw = plan.get("lanes")
    if not isinstance(raw, list):
        return []
    return [{k: t.get(k) for k in keys} for t in raw if isinstance(t, dict) and str(t.get("task") or "").strip()][:MAX_LANES]


def brief_key(spec: dict) -> str:
    """A short id for everything a brief asks and how: two briefs with the same id are the same work. Kept on the lane's stored
    record, which holds the task but not the method."""
    text = "\n".join(" ".join(str(spec.get(k) or "").lower().split())
                     for k in ("task", "deliverable", "constraints", "agent_type", "tools"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


MAX_BRIEF_RUNS = 3   # times one task may be sent in a mission, however its method is worded


def _not_run_before(lane_specs: list[dict], history: list[dict]) -> tuple[list[dict], list[str]]:
    """The briefs worth starting, and a line for each one left out.

    Motivation: live AURATE (round 20261128-063203) sent the same six briefs fifteen times and each run read the same pages. The
    first rule compared names and counted shared words, and in mission FOURDAY (2026-12-22) it refused, three times, a lead that
    had read why its five lanes failed and sent them again with another method.
    Logic: whether a changed brief is worth running is the lead's judgement. Code leaves out only what cannot help: a brief sent
    word for word again after it reported, a task an earlier lane met, and a task already sent MAX_BRIEF_RUNS times. Read from
    the stored history, so a replay leaves out the same briefs."""
    ran = [h for h in history if isinstance(h, dict) and h.get("kind") == "subagent" and h.get("lane")]
    task = lambda s: " ".join(str(s.get("task") or "").lower().split())  # noqa: E731
    keep, skipped = [], []
    for sp in lane_specs:
        same = [h for h in ran if task(h) == task(sp)]
        reported = [h for h in same if h.get("status") in ("met", "partial", "not_met")]
        why = ("met" if any(h.get("status") == "met" for h in same) else
               f"sent {len(same)} times" if len(same) >= MAX_BRIEF_RUNS else
               "the same brief word for word" if any(h.get("brief") == brief_key(sp) for h in reported) else "")
        if why:
            skipped.append(f"{str(sp.get('name') or sp.get('task'))[:60]}: {why}")
        else:
            keep.append(sp)
    return keep, skipped


def lane_brief(lane_id: str) -> str:
    return (f"You are research lane {lane_id}, one of several lanes working at the same time for a lead agent. Stay in your "
            "own lane: another lane's task stays with that lane. A report another lane has not "
            "handed over yet is not there to read. A search angle another lane could also take can be claimed on "
            "the board (board action=claim); a taken angle is already held. Post each solid finding to the board (kind "
            "finding, with the figure, unit, date and source id) as soon as you have it, so other lanes can build on it. Ask "
            "another lane or the lead with kind question; answer questions sent to you with kind answer. You cannot ask the "
            "person: post the question to the lead instead and carry on with what you can do.")


def _supersede(ctx: Ctx, old_id: str, new_id: str) -> None:
    """Record that ``new_id`` completed the brief ``old_id`` stopped on, and settle the old session. Safe to repeat on a replay."""
    from prophet_agent.runtime.agent_sessions import AgentSessions, SessionConflict
    sessions = AgentSessions(ctx.store)
    try:
        if sessions.get(ctx.mission_id, old_id)["status"] in ("partial", "failed", "checkpoint", "running"):
            sessions.append(ctx.mission_id, old_id, "superseded", {"by": new_id}, idem_key="superseded")
            sessions.transition(ctx.mission_id, old_id, "superseded", reason=f"{new_id} completed this brief from a handoff")
    except (KeyError, SessionConflict):
        pass                            # a mission recorded without agent sessions has nothing to settle


# Figures and contrary evidence (deep research, 2026-12-23). A figure keeps the fields a reader needs to compare it with another
# lane's: its unit, the date it is for (as_of, as the source gives it) and its source. Only name and value are required, so a
# model that leaves the rest out still gets a valid report; the digest shows what is missing as null.
FIGURE_TEXT = {"name": 120, "value": 60, "unit": 40, "as_of": 20, "source": 200}
CONTRARY_MAX = 4
CONFLICT_TOLERANCE = 0.01   # two values for one name, unit and date differ materially above this relative gap


def figure_fields(f: Any) -> dict:
    """A figure as the report stores it: name, value, unit, as_of and source, trimmed; a missing field is left out."""
    if not isinstance(f, dict):
        return {}
    out = {}
    for key, cap in FIGURE_TEXT.items():
        value = " ".join(str(f.get(key) or "").split())[:cap]
        if value:
            out[key] = value
    return out


def contrary_of(report: Any) -> list[str]:
    """The strongest evidence against a report's answer, as the researcher wrote it (dated where it could be)."""
    raw = report.get("contrary") if isinstance(report, dict) else None
    if not isinstance(raw, list):
        return []
    return [" ".join(str(x).split())[:300] for x in raw if str(x).strip()][:CONTRARY_MAX]


def extend_sub_schema(schema: dict) -> dict:
    """The sub-agent verdict schema with the figure fields and the contrary-evidence field added (all optional). goal.py calls
    this on SUB_EVAL_SCHEMA; the old literal keeps its required keys."""
    fig = schema["properties"]["figures"]["items"]
    dated = {
        "unit": {"type": "string", "maxLength": 40, "description": "the unit as the source prints it, such as %, $m or persons"},
        "as_of": {"type": "string", "maxLength": 20,
                  "description": "the date the figure is for or was published, as the source gives it (YYYY, YYYY-MM or "
                                 "YYYY-MM-DD); empty when the source gives none"},
        "source": {"type": "string", "maxLength": 200, "description": "the source id (S-number) or the publisher and page"}}
    figures = {**schema["properties"]["figures"], "items": {**fig, "properties": {**fig["properties"], **dated}}}
    contrary = {"type": "array", "maxItems": CONTRARY_MAX, "items": {"type": "string", "maxLength": 300},
                "description": "the strongest evidence against your answer, each with its date; an empty list when you found none"}
    return {**schema, "properties": {**schema["properties"], "figures": figures, "contrary": contrary}}


def _number(value: str) -> float | None:
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", value or "")
    return float(m.group().replace(",", "")) if m else None


def _differ(a: str, b: str) -> bool:
    x, y = _number(a), _number(b)
    if x is None or y is None:
        return " ".join(a.lower().split()) != " ".join(b.lower().split())
    return abs(x - y) > CONFLICT_TOLERANCE * max(abs(x), abs(y), 1e-12)


def conflicts(lane_rows: list[tuple[str, list[dict]]]) -> list[dict]:
    """Two or more lanes giving materially different values for one figure: the same name, unit and as_of date, read from
    the structured fields (never the prose). ``lane_rows`` is (lane id, its figures). A figure without a date is not compared."""
    groups: dict[tuple[str, str, str], list[tuple[str, dict]]] = {}
    for lane_id, figs in lane_rows:
        for f in figs:
            if not isinstance(f, dict) or not f.get("as_of") or not f.get("value"):
                continue
            key = (" ".join(re.sub(r"[^a-z0-9]+", " ", str(f.get("name", "")).lower()).split()),
                   " ".join(str(f.get("unit", "")).lower().split()), " ".join(str(f["as_of"]).split()))
            groups.setdefault(key, []).append((lane_id, f))
    out = []
    for (name, unit, as_of), items in groups.items():
        if len({lane for lane, _ in items}) < 2:
            continue
        values = [str(f["value"]) for _, f in items]
        if not any(_differ(values[0], v) for v in values[1:]):
            continue
        out.append({"name": items[0][1].get("name"), "unit": unit or None, "as_of": as_of,
                    "values": [{"lane": lane, "value": f.get("value"), **({"source": f["source"]} if f.get("source") else {})}
                               for lane, f in items],
                    "action": "resolve it with a tool, or name both values and their sources in the answer"})
    return out


def _digest(results: list[dict], board_to_lead: list[dict]) -> dict:
    rows = []
    for r in results:
        figures = [f for f in (r.get("figures") or []) if isinstance(f, dict)]
        findings = [str(f) for f in (r.get("findings") or [])]
        files = list(r.get("files") or [])
        contrary = contrary_of(r)
        shown_figs = []
        for f in figures[:6]:
            view = {"name": f.get("name"), "value": f.get("value"), "unit": f.get("unit"), "as_of": f.get("as_of"),
                    "source": f.get("source")}
            if "sourced" in f:
                view["sourced"] = f["sourced"]
            shown_figs.append(view)
        # Round-trip rule (deep research 2026-12-23): a cut is said, never silent, so the lead knows what to read in full.
        left_out = {k: n for k, n in (("findings", len(findings) - 4), ("figures", len(figures) - 6),
                                      ("files", len(files) - 6), ("contrary", len(r.get("contrary") or []) - CONTRARY_MAX))
                    if n > 0}
        rows.append({"lane": r.get("agent_id"), "name": r.get("name"), "type": r.get("agent_type"),
                     "status": r.get("status"), "task": str(r.get("task") or "")[:140],
                     **({"successor_of": r["successor_of"]} if r.get("successor_of") else {}),
                     **({"superseded_by": r["superseded_by"]} if r.get("superseded_by") else {}),
                     "findings": [f[:200] for f in findings[:4]],
                     "figures": shown_figs,
                     **({"contrary": [c[:200] for c in contrary[:2]]} if contrary else {}),
                     "files": files[:6],
                     **({"left_out": left_out} if left_out else {}),
                     **({"unverified": r["unverified"][:6]} if r.get("unverified") else {}),
                     **({"error": str(r.get("reason") or "")[:200]} if r.get("status") in ("failed", "budget") else {})})
    done = sum(1 for r in results if r.get("status") == "met")
    found = conflicts([(str(r.get("agent_id")), [f for f in (r.get("figures") or []) if isinstance(f, dict)])
                       for r in results])
    out = {"kind": "lanes", "lanes": rows, "summary": f"{len(results)} lanes: {done} met their brief",
           "to_lead": [{k: m[k] for k in ("seq", "sender", "kind", "text")} for m in board_to_lead][-30:],
           "note": "each lane's full report follows this digest; read_observation pages a long one"}
    if found:
        out["conflicts"] = found
        out["summary"] += f"; {len(found)} figure(s) conflict between lanes: resolve them or name both values"
    return out


SUCCESSOR_HANDOFF = 2_400   # characters of the earlier lane's work a successor's brief carries
BRIEF_CHARS = 1_200         # characters of the lead's brief a successor keeps when the handoff is added
_STALL_REASON = "repeating the same step"


def successor_wanted(obs: Any) -> bool:
    """True for a lane that ended on a stall or an exception with no usable finish, which gets one fresh-context successor.

    Mission 19 (owner, 2026-12-07; panel rounds 20261207-092244 and -100906): of 24 lane reports that ended partial, 15 were
    repeat stops. The stall resume (goal.SUB_STALL_NOTE) re-enters the same context, which holds the loop, and rescued none of
    seven. Anthropic's long-running agent harness and OpenCode's child sessions both start the next worker from a handoff, not
    from the worn context. Read from the lane's stored result, so a replay starts the same successors."""
    if not isinstance(obs, dict) or obs.get("successor_of") or obs.get("status") not in ("partial", "not_met", "failed"):
        return False
    if obs.get("status") == "failed":
        return "BudgetExceeded" not in str(obs.get("reason") or "")
    return _STALL_REASON in str(obs.get("reason") or "")


def handoff_task(task: str, obs: dict, agent_id: str) -> str:
    """The successor's task: the brief unchanged, then what the earlier lane read and the calls that led nowhere."""
    from prophet_agent.runtime import goal            # late: goal imports this module
    note = goal._stall_resume_note(obs.get("evidence") or []) if obs.get("evidence") else ""
    dead = note.split("Dead ends:", 1)[1].strip() if "Dead ends:" in note else ""
    work = str(obs.get("answer") or "").strip()
    head = (f"HANDOFF from lane {agent_id}, which worked this brief and stopped ({str(obs.get('reason') or 'it failed')[:160]}). "
            "You start with a clean context; its steps are not yours. Build on what it established, do not send its dead ends "
            "again with other wording, take what is still open from a different site or tool, and finish with what you "
            "found and what you could not.")
    body = ("\n\nWhat it established or read:\n" + work[:SUCCESSOR_HANDOFF] if work else "") + \
           ("\n\nDead ends:\n" + dead[:900] if dead else "")
    # Only the brief is cut: the handoff's own header and the predecessor's findings are kept whole (deep research, 2026-12-23;
    # the whole string used to be cut, so a long brief lost the work it was meant to hand over).
    brief = str(task).strip()
    if len(brief) > BRIEF_CHARS:
        brief = brief[:BRIEF_CHARS] + f" ...[brief cut at {BRIEF_CHARS} characters; the lead holds the full text]"
    return brief + "\n\n" + head + body


# Round 20261210-181102 (AURATE f3f4ae03): the fundamentals check refused the finish four times for driver families with no
# traced research; each time the lead sent five researcher lanes, which fetched 167 pages and recorded 4 findings, because
# the researcher type has no driver_map and only lanes whose brief happened to list it could record. A researcher lane in a
# mission with driver_map gets it, and its lane brief ends with this line (the task stays the lead's own words, as the
# activity panel shows it and the repeat check compares it).
RECORD_NOTE = (" Each driver of the target you found can be recorded with driver_map action record: its family, "
               "the signal, how it acts on the target, and the evidence (the URL or run id of the call where you read it). "
               "Where you can, give its route (the steps from cause to effect), its size with unit and horizon or why it is not sized, "
               "what that size rests on, how sure you are, and any factor it overlaps; and give the figures it rests on as figures.")


def _with_recording(spec: dict, tools: dict[str, Tool], lane: dict) -> tuple[dict, dict]:
    """The spec and lane brief a researcher lane runs with: driver_map added to its tools when the mission has it, and the
    record line in its brief."""
    if spec.get("agent_type") != "researcher" or "driver_map" not in tools:
        return spec, lane
    base = [*(t for t in (spec.get("tools") or []) if isinstance(t, str) and t != "driver_map"), "driver_map"]
    return {**spec, "tools": base}, {**lane, "brief": lane["brief"] + RECORD_NOTE}


def run_lanes(ctx: Ctx, brain: Any, plan: dict, tools: dict[str, Tool], cfg: Any, context: str, history: list[dict],
              one_agent: Callable[..., dict], branch_block: int, workers: int = DEFAULT_WORKERS) -> list[dict]:
    """Runs the plan's lanes and returns their reports followed by one ``lanes`` digest."""
    if cfg.depth > 0:
        return [{"kind": "lanes", "error": "a lane cannot start lanes; do the work yourself or post to the lead"}]
    lane_specs = specs(plan)
    if not lane_specs:
        return [{"kind": "lanes", "error": "lanes needs a list of 1 to 50 briefs, each with a task"}]
    from prophet_agent.runtime import agents
    unknown = [sp["agent_type"] for sp in lane_specs if sp.get("agent_type") and agents.get(sp["agent_type"]) is None]
    if unknown:
        return [{"kind": "lanes", "error": f"unknown agent_type {unknown}; types: {', '.join(agents.TYPES)}"}]
    started = sum(1 for h in history if h.get("kind") == "subagent")
    if started + len(lane_specs) > MAX_LANE_AGENTS:
        return [{"kind": "lanes", "error": f"this mission already started {started} sub-agents; at most {MAX_LANE_AGENTS}. "
                 "Start fewer lanes or do the step yourself."}]
    for sp in lane_specs:
        sp["agent_type"] = sp.get("agent_type") or "researcher"
    lane_specs, skipped = _not_run_before(lane_specs, history)
    if not lane_specs:
        return [{"kind": "lanes", "error": "every lane in this plan already ran in this mission ("
                 + "; ".join(skipped[:8]) + "). Their reports are available (kind subagent). Lanes that go about it another "
                 "way remain available: other sources, another method or a narrower task"}]
    ids = [f"a{started + 1 + k}" for k in range(len(lane_specs))]
    # Each lane draws on the delegated allowance; a fan-out adds its share for this part, the same on every replay.
    budget = ctx.rt.budget
    if budget.get("max_delegated_calls") is not None:
        budget["max_delegated_calls"] = int(budget["max_delegated_calls"]) + LANE_CALLS * len(lane_specs)
    base = (ctx.step_idx + 2) * branch_block
    results: list[Any] = [None] * len(lane_specs)
    stops: list[BaseException | None] = [None] * len(lane_specs)

    def work(k: int) -> None:
        end_idx = base + (k + 1) * LANE_STRIDE - 1
        stored = ctx.store.step_record(ctx.mission_id, end_idx)
        if stored is not None and stored.get("status") == "done":
            results[k] = stored["v"]
            return
        lane_ctx = ctx.branch(base + k * LANE_STRIDE)
        siblings = [{"id": ids[j], "name": sp.get("name"), "task": sp.get("task")}
                    for j, sp in enumerate(lane_specs) if j != k]
        lane = {"id": ids[k], "roster": [i for i in ids if i != ids[k]], "siblings": siblings,
                "brief": lane_brief(ids[k])}
        try:
            spec, lane = _with_recording(lane_specs[k], tools, lane)
            obs = one_agent(lane_ctx, brain, spec, started + 1 + k, tools, cfg, context, history, lane=lane)
        except (Cancelled, LeaseLost, OutcomeUnknown, Paused, ReplayDiverged) as exc:
            stops[k] = exc
            return
        except BudgetExceeded as exc:
            if exc.which == "max_seconds":
                stops[k] = exc          # the mission's own time is up: checkpoint, and the lane resumes on Continue
                return
            obs = {"kind": "subagent", "agent_id": ids[k],
                   "name": names.for_task(lane_specs[k]["task"], lane_specs[k].get("name")),
                   "agent_type": lane_specs[k]["agent_type"],
                   "task": str(lane_specs[k]["task"]).strip(), "status": "budget", "answer": "",
                   "reason": f"the lane reached its {exc.which} allowance", "evidence": []}
        except Exception as exc:        # noqa: BLE001 - one lane's failure is its result, not the mission's
            obs = {"kind": "subagent", "agent_id": ids[k],
                   "name": names.for_task(lane_specs[k]["task"], lane_specs[k].get("name")),
                   "agent_type": lane_specs[k]["agent_type"],
                   "task": str(lane_specs[k]["task"]).strip(), "status": "failed", "answer": "",
                   "reason": f"{type(exc).__name__}: {str(exc)[:300]}", "evidence": []}
        obs = {**obs, "lane": True, "brief": brief_key(lane_specs[k])}
        results[k] = ctx.branch(end_idx).step(f"lane:{ids[k]}:end", lambda _c: obs)

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(lane_specs)))) as pool:
        list(pool.map(carry_run(work), range(len(lane_specs))))
    for kind in (Cancelled, LeaseLost, OutcomeUnknown, Paused, ReplayDiverged, BudgetExceeded):
        for exc in stops:
            if isinstance(exc, kind):
                raise exc
    # Second wave: one fresh-context successor for each lane that stalled or failed, in the ledger slots after the first wave
    # (BRANCH_BLOCK holds 52 lane blocks; a plan of more than 50 lanes leaves fewer slots, and a lane without one keeps its result).
    n = len(lane_specs)
    # A successor is a sub-agent of the mission too: it takes a place under MAX_LANE_AGENTS like any other lane.
    room = MAX_LANE_AGENTS - started - n
    wanted = [k for k in range(n) if successor_wanted(results[k])][:max(0, min(room, branch_block // LANE_STRIDE - n - 1))]
    succ: list[tuple[int, int, str]] = []        # (first-wave index, slot index, successor id)
    for j, k in enumerate(wanted):
        succ.append((k, n + j, f"a{started + n + 1 + j}"))
    if succ:
        if budget.get("max_delegated_calls") is not None:
            budget["max_delegated_calls"] = int(budget["max_delegated_calls"]) + LANE_CALLS * len(succ)
        results.extend([None] * len(succ))
        stops.extend([None] * len(succ))

        def work2(item: tuple[int, tuple[int, int, str]]) -> None:
            slot, (k, at, sid) = item
            end_idx = base + (at + 1) * LANE_STRIDE - 1
            stored = ctx.store.step_record(ctx.mission_id, end_idx)
            if stored is not None and stored.get("status") == "done":
                results[n + slot] = stored["v"]
                return
            prev = results[k]
            spec = {**lane_specs[k], "task": handoff_task(lane_specs[k]["task"], prev, ids[k])}
            lane_ctx = ctx.branch(base + at * LANE_STRIDE)
            siblings = [{"id": ids[j], "name": sp.get("name"), "task": sp.get("task")} for j, sp in enumerate(lane_specs) if j != k]
            lane = {"id": sid, "roster": [i for i in ids if i != ids[k]], "siblings": siblings, "brief": lane_brief(sid)}
            try:
                spec, lane = _with_recording(spec, tools, lane)
                obs = one_agent(lane_ctx, brain, spec, started + n + 1 + slot, tools, cfg, context, history, lane=lane)
            except (Cancelled, LeaseLost, OutcomeUnknown, Paused, ReplayDiverged) as exc:
                stops[n + slot] = exc
                return
            except BudgetExceeded as exc:
                if exc.which == "max_seconds":
                    stops[n + slot] = exc
                    return
                obs = {"kind": "subagent", "agent_id": sid, "name": names.for_task(spec["task"], lane_specs[k].get("name")),
                       "agent_type": spec["agent_type"], "task": str(lane_specs[k]["task"]).strip(), "status": "budget",
                       "answer": "", "reason": f"the lane reached its {exc.which} allowance", "evidence": []}
            except Exception as exc:    # noqa: BLE001 - a successor's failure is its result
                obs = {"kind": "subagent", "agent_id": sid, "name": names.for_task(spec["task"], lane_specs[k].get("name")),
                       "agent_type": spec["agent_type"], "task": str(lane_specs[k]["task"]).strip(), "status": "failed",
                       "answer": "", "reason": f"{type(exc).__name__}: {str(exc)[:300]}", "evidence": []}
            # The brief shown for the successor is the lead's own, not the handoff text.
            obs = {**obs, "lane": True, "successor_of": ids[k], "task": str(lane_specs[k]["task"]).strip(),
                   "brief": brief_key(lane_specs[k])}
            results[n + slot] = ctx.branch(end_idx).step(f"lane:{sid}:end", lambda _c: obs)

        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(succ)))) as pool:
            list(pool.map(carry_run(work2), enumerate(succ)))
        for slot, (k, _at, sid) in enumerate(succ):
            done = results[n + slot]
            if isinstance(done, dict) and done.get("status") == "met":
                _supersede(ctx, ids[k], sid)
                results[k] = {**results[k], "superseded_by": sid}
    for kind in (Cancelled, LeaseLost, OutcomeUnknown, Paused, ReplayDiverged, BudgetExceeded):
        for exc in stops:
            if isinstance(exc, kind):
                raise exc
    to_lead = ctx.step("lanes:board", lambda c: c.store.board_read(c.mission_id, "lead", limit=200))
    reports = [r for r in results if isinstance(r, dict)]
    digest = _digest(reports, to_lead if isinstance(to_lead, list) else [])
    if skipped:
        digest["not_started_again"] = skipped
    return reports + [digest]
