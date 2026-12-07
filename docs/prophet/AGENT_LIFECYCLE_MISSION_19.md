# Mission 19: sub-agent lifecycle, from "Partly done" under a closed mission to a settled ledger

Owner request, 2026-12-07: sub-agents and side agents read "partially done", "not finished", "error", "stopped" or "working" under
missions that had already closed; lanes are not bounded, durable or low-error across a long horizon. Research notes behind this
are in `research_notes/Durable subagents and forecast drivers/` (git-ignored working files): Claude/ChatGPT lifecycle, OpenCode /
Cursor / Codex, durable-execution patterns (Temporal, Step Functions, LangGraph, OpenAI Agents SDK), and a read-only study of the
installed Claude apps.

## Measured before (data/prophet.sqlite, 2026-12-07 11:20)

- `child_agents`: 52 completed, 26 partial, 3 running (the 3 belong to a mission that was still running).
- `child_agent_events` kind `report`: 72 reports; 47 met, 24 partial. The 24: 15 stopped on repeating one call (mostly a
  `web_fetch` of a page already answered 404), 7 finished with figures no call printed, 3 finished short of the brief.
- The stall resume added in Mission 18 re-enters the same context; it rescued 0 of 7 in round 233057.
- Nothing settled a partial lane when its mission ended: `store._close_agents` closed only `created` / `running` rows.

## Design (what mature systems do, and the part adopted here)

| Pattern | Source | Adopted |
|---|---|---|
| A stopped or limit-hit child hands back partial output, marked partial; the parent decides | Claude Code sub-agents, OpenCode `max-steps` | already present (`partial_report`); kept |
| Next worker starts from a handoff, not from the worn context | Anthropic long-running agent harness (progress file, fresh session); OpenCode child sessions | `lanes.successor_wanted`, `lanes.handoff_task`: one fresh-context successor per stalled or failed lane |
| Parent close policy: no child outlives the parent without a recorded disposition | Temporal ParentClosePolicy | `store.reconcile_agents` runs when a mission ends; interrupted / checkpoint missions keep their agents resumable |
| Terminal-state invariant with a reason on every transition | durable-execution note, invariants 1 to 3 | new terminal sessions `completed_with_gaps` and `superseded`, each with a status event that says why |
| Idempotent delivery keyed by an id | OpenCode `subagent-completion.ts` | `superseded` event keyed `superseded`; a replay is a no-op |
| Bounded retries: one retry, then the result stands | Step Functions retry fields; Temporal retry policy | one successor per lane, its allowance added to `max_delegated_calls`, no successor of a successor |

## Changes

- `runtime/lanes.py`: second wave after the first pool. A lane that ended `partial` on a repeat stop, or `failed` (not a budget
  stop), starts one successor in a ledger slot after the first wave, with the lead's brief plus a handoff (what the earlier lane
  read, its dead ends). A met successor marks the earlier lane `superseded` (session and digest). Slots: `BRANCH_BLOCK // LANE_STRIDE`
  blocks, so a plan of more than 50 lanes leaves fewer. Replay reads every stored step; no new model call.
- `runtime/grounding.strip_unverified` and `goal._one_agent`: a lane report whose only fault is lines with figures no call printed
  ends `met` with those lines left out and named under `limits`, when at least 40 % of the report stays and its own calls found
  something. Otherwise it still ends partial.
- `runtime/agent_sessions.py`: statuses `completed_with_gaps` and `superseded`; `failed` may become `superseded`; both can be
  resumed by id.
- `runtime/store.py`: `reconcile_agents` (partial / checkpoint agents of an ended mission, the lead `main` included, become
  `superseded` or `completed_with_gaps`; a reopened lead resumes from `completed_with_gaps` as from `partial`), called from `_close_agents` for every ending except interrupted and checkpoint.
- `api/activity.py` and the web status maps: "Done, with gaps" and "Replaced by a retry"; a lane with a report reads "Done, with
  gaps" once its mission closed, never "Partly done".
- `api/side_agents.py`: a finished side request's agent row maps `partial`, `stalled` and `impossible` to
  `completed_with_gaps` (it was inserted with the mission status as written). Test in `test_side_agents.py`.
- `scripts/workflows/reconcile_agents.py`: the same settlement for missions that ended before this change, and removal of sandbox
  run folders older than 14 days that no running mission refers to. Dry run unless `--apply`.
- Tests: `tests/prophet_agent/test_lane_successors.py`.

## Read from the shipped Claude apps (static, `rea_claude_local_lifecycle.md`; observed, not run)

Claude Code 2.1.304 (Bun standalone) writes a sub-agent's terminal state only `WHERE` it is still running, so a late kill or a late
result cannot overwrite it; here `AgentSessions.transition` already refuses an edge that is not in `_TRANSITIONS`. The desktop app
reconciles on load: it stamps an unfinished turn "process_interrupted" and continues it only inside gates (age under 24 hours, same
person, no queued input, not parked after repeated crashes); `store.sweep` plus `_close_agents(..., "interrupted")` is the
equivalent here and is unchanged. Items from that note not built yet, in the order worth doing next: an inactivity limit with a
liveness probe per lane (the desktop uses about 16 minutes), a crash-loop budget that parks a lane kind after 5 consecutive
failures, a cap on how often a finished side request wakes its parent (10 per person message), and a `killed_by` reason on a
cancelled lane (user, parent, timeout).

## Not measured live yet

- Whether successors rescue more lanes than the same-context resume (0 of 7). Read `successor_of` rows in `child_agent_events`
  after the next rounds on a sha containing this change; the figure to report is met successors over successors started.
- Whether stripping unsupported lines loses a figure the lead needed (read `limits` on met lanes).
- Lane retries add model calls and minutes to a round (EPL already up to 72 minutes); watch `minutes` in `rounds.jsonl`.
- Research gaps (see the notes): Cursor and Codex cloud task states, OpenCode's doom-loop detector threshold, whether Claude Code
  reaps top-level background agents on process exit are UNVERIFIED and are not assumed here.
