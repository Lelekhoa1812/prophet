# Mission 17: agent platform to enterprise grade (opened 2026-12-06)

The owner's three features, broken into requirements, each with its status, its evidence and what done requires. It
continues [Mission 16](AGENT_PLATFORM_MISSION_16.md) and carries Mission 15's open items
([AGENT_PLATFORM_MISSION.md](AGENT_PLATFORM_MISSION.md)). The bar: a requirement is done only when a test proves the
behaviour and, where it shows in live runs, a panel round measures it. Status words: **done** (tested), **built**
(code in, live effect not yet measured), **open**.

Sources: the research report `reports/Agent delegation wire protocols.md` and its notes (git-ignored), read from A2A v1.0
(proto on main), OpenCode v2.4.5 source, the Codex source checked out locally, the shipped Claude Code 2.1.304 bundle and
the Claude Code docs. Three read-only audits of this repository (2026-12-06) supplied the gaps marked "audit".

## Reference mechanisms this mission relies on

| Mechanism | A2A v1.0 | OpenCode v2.4.5 | Codex (source) | Claude Code 2.1.304 |
|---|---|---|---|---|
| Child identity | server `taskId`, `contextId` per conversation | child `sessionID` returned at once | `agent_id` (v1), `task_name` path (v2) | `agentId`, optional `name` |
| Resume | new Message on the same `taskId` (input-required) | `subagent` with `sessionID` | `resume_agent(id)`; v2 `followup_task` | `SendMessage` to the agent id or name |
| Result back | Task status plus Artifacts; no partial state | outbox row, then a `background-result` message in the parent inbox | `FINAL_ANSWER` message / `subagent_notification` | `task-notification` with status and result; report through an explicit hand-back tool |
| States | SUBMITTED, WORKING, INPUT_REQUIRED, AUTH_REQUIRED, COMPLETED, FAILED, CANCELED, REJECTED | running, then the result | pending_init, running, interrupted, completed, errored, shutdown, not_found | completed, failed, killed, blocked |
| At the step limit | n/a | tools withdrawn, text-only summary asked for | none found | "stopped at its N-turn limit", PARTIAL output kept |
| Side question | n/a | n/a | n/a | `/btw`: no tools, one turn, kept out of the transcript |

## FEAT 1: skills and tools orchestration

| Req | What it needs | Status | Evidence / gap |
|---|---|---|---|
| 1a | Compact catalogue, contracts and skill bodies loaded on demand, loaded skills kept after compaction | done | playbooks folded by compaction are restated (two newest, 3,000 characters each, `_folded_playbooks`); deferred entries are one full sentence (`catalogue.one_line`); unknown tools get the nearest names and every name; `test_a2a_protocol.py` |
| 1b | snake_case names of at most three words, old names still resolve | done | Mission 16; `test_skill_tool.py`, `test_capability_catalogue.py` |
| 1c | Grouped by feature, not one flat list | done | every default and runtime tool has a group (Memory and coordination, Data tables added); `test_capability_catalogue.py` |
| 1d | Dynamic tool loop with bounded discovery and correct type ceilings | built | the listing falls back to names by group past 3,500 characters of deferred entries (`DEFERRED_BUDGET`); a type with none of its tools is refused with the fix before it runs. Kept by decision: a brief may name extra mission tools (live AURATE round 20261128-063203 needed download tools in analyst lanes). Not a defect: `save_table` compares the content digest and returns `unchanged` on a retry |
| 1e | The planner prompt names load_tools and the workspace | done | planner.v43 rules 15, 28b, 28c |

## FEAT 2: sub-agent delegation and durable sessions

| Req | What it needs | Status | Evidence / gap |
|---|---|---|---|
| 2a.1 | Repeats do not end productive lanes | built | Mission 16 (`test_subagent_durability.py`). Measured, one round each (panel subagent_health): round 20261206-141531 on cac1967 had 25 sub-agents, 0 met, 11 repeat stops; round 20261206-144253 on f8e8b1b had 20, 14 met (0.70), 2 repeat stops. More rounds needed before calling it done |
| 2a.2 | Refusals for unpublished data end met with limits | built | Mission 16 plus Mission 17: criteria marks on the agent's own steps accept at the first refusal |
| 2a.3 | Long horizons: a productive child keeps checkpointing in further parts | built | `child_segments` uncapped under collaboration; budget and stop rules now stated in the brief |
| 2b.1 | Brief carries goal, why, done-when criteria, scope, the person's decisions, budget and stop rules | done | `runtime/a2a.py`, `_child_brief`; `test_a2a_protocol.py` |
| 2b.2 | Report carries an A2A state, outcome, each criterion checked against the child's own steps, artifacts, budget used and the resume id | done | `a2a.report`; marks without real steps read as open |
| 2b.3 | Resume continues the same agent, session and transcript | done | audit gap 1 fixed: id kept, `resumed` event, completed to running only through `resume()`, run-suffixed transcript keys; distinct agents count against the limit; `test_subagents.py` |
| 2b.4 | Child transcript independent of the parent ledger | done | 2026-12-06 investigation: within a mission the child's steps are its own top-level ledger steps, mirrored to its session transcript (`on_step`), and a replay rebuilds them from those steps; compaction folds only the view, never the history list, so `resume` always finds the full prior run. The gap that remains is across notebook turns: each turn is a new mission, so `resume: a3` from an earlier turn finds no agent. Fixed: each earlier turn in the notebook context lists its agents as `t<seq>.aN`; `resume: t2.a1` reads that agent's newest `report` event from its own session transcript (the earlier turn has finished, so the read is stable on replay) and continues its history under a new id in this turn; bad references get a precise refusal. `test_mission17_review.py::test_a_later_turn_resumes_an_agent_of_an_earlier_turn` |
| 2c.1 | Agents message each other; messages survive restarts | done | Mission 15 inbox and roster (audit: sound) |
| 2c.2 | The lead reads a child's full report through a tool | done | read_observation pages a sub-agent's report (answer, structured report, findings; not its working). Before, the view told the planner to page a cut lane report and the pager refused every non-tool step. The roster tool's excerpts of oversized events (audit gap 11) stay; the report is now reachable through the evidence |
| 2d.1 | /agents: the orchestrator plans named sub-agents | built | `commands.py` validator. The session view now shows the done-when checklist with its outcome, the durable session status and the messages the agent sent and received (`activity.agent_session`, `AgentSession.tsx`; `test_activity_panel.py`). Rendered and inspected 2026-12-06 in light and dark on a scripted two-lane mission, no console errors; session steps are numbered per agent instead of by ledger branch index (was "Step 401902") |
| 2d.2 | /btw: side question in a bounded durable session that reports back | built | a finished side answer is filed in full as `sides/<id>.md` in the notebook workspace (listed each turn, readable and searchable); later turns already carry side answers (`notebooks.py` context; audit gap 7 was wrong) and now point to the full file; the side sees up to 4,500 characters of the notebook's recent exchanges within 7,500 (was 1,600 of 3,600). By design it is a full durable mission with tools, unlike Claude Code's tool-less one-turn /btw, because the owner asked for a bounded durable side session that reports back |
| 2d.3 | Lead session status closes when the mission ends | done | `_close_main`, reopened by a later part; `test_a2a_protocol.py` |

## FEAT 3: files writer and dynamic context

| Req | What it needs | Status | Evidence / gap |
|---|---|---|---|
| 3a | Typed folders and templates (research, findings, ADRs, plans, missions, learnings, runbook) | done | Mission 16; `test_workspace_spaces.py` |
| 3b | Quick reference across sessions and agents | done | notebook and project spaces; per-turn index; `test_workspace_spaces.py` |
| 3c | Create, delete, edit, patch, grep, glob; commands and files remembered past compaction and delegation | done | Mission 16 tools; runbook folder; index rebuilt each turn |
| 3d | Agents actually use it in live runs | open | measure workspace writes per panel mission; the store had no workspace rows on 2026-12-06 |

## Cleanup

- 2026-12-06 survey: no notebooks or sessions qualify (the panel loop removes its previous round and keeps the current
  and previous ones).
- 2026-12-06 sweep: 1,020 sandbox run folders older than 48 hours and named by no mission or source were removed with the
  rules of `cache_clear` (`_kept_run_ids`, `_older`, `_remove_run`), the kept set read again just before removal:
  695,429,629 bytes. 12,928 folders remain, all newer or referenced. Logs and the research cache were left alone: the
  research cache is live and the older API logs may be audit evidence.

## Independent review (2026-12-06)

A fresh reviewer read the Mission 16 and 17 diff without this mission's reasoning. Findings and what was done, each pinned by
`tests/prophet_agent/test_mission17_review.py` unless noted:

1. Seeded results kept the lead's step numbers, so `read_observation` paged the wrong call. Seeds are numbered by position.
2. A resume replayed after the agent's status moved conflicted on its idempotency key. The keyed payload holds only the brief.
3. Moving a file onto a deleted path restarted its version numbers and overwrote archived history. Numbers continue past
   the archive; the archive uses plain inserts.
4. A regular expression from an agent could backtrack for minutes. Grep runs under a 2 s deadline, on at most 1,000
   characters a line, with the `regex` module's timeout or, without it, a refusal of nested repeats.
5. An `unavailable` mark may cite a successful call. Kept by decision: a successful call can be the evidence that a figure is
   not published (an empty table, a 404 page from the publisher's own site).
6. A long `MEMORY.md` could fill the manifest and push out the file list. Its head is capped at 1,200 characters.
7. Text booleans such as `"false"` were read as true. They are refused.
8. An unknown status reported `TASK_STATE_COMPLETED`, and a task still working got a criteria outcome. Unknown is
   `TASK_STATE_UNSPECIFIED` with outcome `unknown`; working and input-required report outcome `working`.
9. The lead's session closed before the pending-tools rule turned `met` into `partial`, and never closed on a budget stop,
   cancellation or failure. It closes after the final status, and on each of those paths; a pause leaves it running.
10. The untried-step check matched substrings, so a bare "2027" counted as done. It needs the whole phrase, at least two
    words, from a call of the same tool.
11. A search snippet was misplaced when case-folding changed the text's length. It falls back to the line start.

## First panel round on the Mission 17 code (2026-12-06)

Round 20261206-160415 on 4238e5a: AURATE, EPL and SPX done_verified, GOLD partial (`blocked_by_check`). Sub-agents: 31, met
share 0.419 (previous round 0.70). The reports showed two causes, both repaired in the next commit:

- Every report read `outcome: incomplete`, met agents included. The lead's auto-delegated briefs carry no `done_when`, so each
  agent had the default criterion, and nothing marked it. The default criterion now stands as met when the run finished
  `met`, no figure is unsourced and the agent made a successful call of its own; the mark says `derived` and cites the step.
  Criteria the lead wrote still need the agent's own marks.
- 12 of the 14 non-met lanes on SPX and gold ended partial with "the dataset scan was never saved". A sub-agent starts with the
  lead's results, a forecast among them, so a research lane with no sandbox was held to the forecast gates. A sub-agent is now
  judged on a forecast only when it made one itself (`_gated_history`).

Workspace (3d): `context_files` has 0 rows after the round, so agents still do not use the workspace unprompted; open.
EPL took 69.6 minutes with 21 lanes; not yet investigated.

## Loop

Each batch runs Investigate, Design, Implement, Execute, Test, Evaluate, Audit, Repair, Refine and Revalidate: the gate
(`scripts/check.sh`) passes before a commit, only this mission's files are staged, and every live claim waits for a panel
round on the new code. Next batches, in order: FEAT 1 loading gaps (1a, 1d); /btw reporting and context (2d.2, 2d.3); full
report reads (2c.2); independent child runtime (2b.4); live measurement of lane outcomes and workspace use.
