# Mission 15: capability loading, durable agents and context workspace

Opened 2026-12-06. Authority: the owner's objective attachment
`f9cc5677-6b0e-4d86-a143-e7374b51dd99/goal-objective.md`.
This mission remains open until the requirements below have current evidence. A passing
unit test establishes only the behavior it exercises; it does not establish live model quality.

## Required outcomes and evidence gates

| ID | Required outcome | Completion evidence | Current state |
|---|---|---|---|
| L1 | One extensible catalogue groups skills/tools by usage; full bodies/contracts load on demand | catalogue invariants, bounded prompt growth benchmark, integration and real-provider traces | Implemented; scaling benchmark beyond current catalogue remains open |
| L2 | Picker uses readable titles; selected composer command uses meaningful snake_case, at most three words | frontend serialization checks and rendered browser inspection | Serialization tests/build pass; rendered browser inspection blocked |
| L3 | Every explicit skill/tool selection loads before planning; selected tool execution cannot be silently skipped | durable activation records, stale/policy rejection, hostile planner tests, real-provider matrix | Hostile planner and bounded real-provider canaries pass; resume drift diagnostic open |
| L4 | Agent-only capabilities remain available internally without crowding the user picker | explicit visibility policy, API/UI coverage | Explicit metadata and permission-constrained discovery tested |
| A1 | `/agents` creates a planned swarm with clear objectives, deliverables and constraints | parser/API/UI, independent child records, real-provider fan-out | Bounded live two-child swarm passes after resume-guidance repair |
| A2 | `/btw` runs an independent side mission while lead work continues, then sends a report back | concurrent lead/side execution, crash/restart, cancellation and notification tests | Scripted concurrency/recovery tests pass; one live end-to-end success and one later checkpoint retained |
| A3 | Each child has durable identity, transcript, memory and progressive compaction | restart before launch/after tool/before handback; thousands of recorded model/tool steps; bounded prompt measurements | Durable mirror and 1,001-call scripted stress pass; independent stable-ID runtime open |
| A4 | Children discover and communicate with siblings and lead | persistent roster/inbox, duplicate delivery and concurrency tests, live collaboration | Durable messaging and scripted collaboration pass; broader live messaging matrix open |
| A5 | Long missions continue while productive; exhausted parts do not masquerade as completion | explicit lifecycle, resumable checkpoints, resource accounting, stall and error matrix | Productive segment continuation tested; general long live horizon open |
| C1 | Every agent can write Markdown in folders with durable descriptions/index | tool integration, persistence and access tests | Storage/tool integration and persistence tests pass |
| C2 | Large documents accept atomic patches with conflict detection | large-file and concurrent stale-patch tests, retry/idempotency checks | Atomic/versioned/idempotent mutation tests pass |
| C3 | Agents find content across files and retrieve bounded ranges with references | search/index freshness, paging tests, real model write/search/patch/read scenario | Bounded indexed search/range tests and live write/search/patch/read canaries pass |
| Q1 | Atomic gap comparison against mature products, with observations distinct from inference | primary-source research and shipped-artifact evidence with version limits | Primary sources reviewed; native decompilation unavailable; full gap comparison open |
| Q2 | Ship to origin/main with quality evaluation | offline gate, frontend build, live matrix, reviewed diff and pushed commits | 4,363 offline tests and frontend build pass; milestone publication pending; full acceptance open |

## Verified baseline gaps

- A selected skill is injected into the planner, but limited to three bodies and 6,000
  characters each. Additional selections and stale identifiers can silently disappear.
- A selected tool receives advisory wording; it is not deterministically loaded or required
  to execute. Mission tool resolution also falls back to the service-wide catalogue,
  potentially describing a tool excluded by notebook policy.
- Composer mentions store the stable identifier but render the readable title after `/`.
- Every tool's full documentation is placed in the planner context. There is no common
  usage/visibility catalogue or explicit contract loader.
- Children share the parent's step ledger and reserve branch ranges, but have no independent
  session/transcript record. Resume depends on a report already in parent history.
- Ordinary delegation has four parallel agents, 24 total, and one extra productive segment.
  Research lanes have separate board machinery. Neither is a durable `/btw` side session.
- Notes allow whole-text write/append only, 6,000 characters per note and 40 notes per scope;
  they lack document paths, version checks, patches, a purpose index and cross-file search.

## Design constraints

Keep the SQLite WAL runtime, lease fences, deterministic step replay and tool idempotency.
Discovery never widens permission. Every mutation made by a runtime must retain its lease
identity. Selected capability records must be persisted before model planning and replay
without rereading mutable external definitions. Separate loading a tool's contract from
executing it with valid arguments. Persist a child's roster and brief before starting work.
Compaction bounds the model view; it must not discard the durable transcript or evidence.
Context updates use versions and transactional search-index refresh. Tool output is bounded,
while stored documents and transcripts can grow across many parts.

## Research evidence and limits

The initial review inspected Claude Code 2.1.304's installed Mach-O arm64 CLI help and
version. REA MCP is absent; pinned REA 6.7.0 diagnostics found stale registration and no
Hopper/Ghidra engine. No client configuration was changed. Executable strings are clues,
not proof of control flow. Native decompilation remains unverified.

Primary references reviewed in the initial delegated research:

- <https://code.claude.com/docs/en/skills>: descriptions first, bodies on invocation,
  invocation visibility controls and skill reattachment after compaction.
- <https://code.claude.com/docs/en/sub-agents>: isolated briefs, independent transcripts,
  resume by ID, own compaction and optional persistent memory.
- <https://code.claude.com/docs/en/memory>: bounded memory entry points and file references.
- <https://code.claude.com/docs/en/commands>: `/btw` side questions; current `/agents`
  behavior is version dependent and must not be assumed from old manager screenshots.
- <https://code.claude.com/docs/en/how-claude-code-works>: deferred tool discovery and
  session persistence. Current documentation can describe features newer than 2.1.304.

No installed `/deep-research` skill was found in the available skill roots. The research
method remains primary-source review plus source/runtime measurements; this absence is
not evidence that research or validation is complete.

## Existing work carried forward

The initial Mission 15 objective superseded the panel loop as the immediate implementation
focus. The owner restored the panel objective on 2026-12-06 through attachment
`3fdaa6d0-cb6a-4211-ad52-f210bc286429/goal-objective.md`; panel measurement is active again.
Mission 15 remains open, and its current implementation is being validated as a milestone.
Historical results and the full previous mission ledger remain authoritative. Pending items remain open unless
current evidence resolves them: panel/fundamentals quality and lane completion, local
provider reliability and trained context size, schema routing measurements, research PDF
routing, old notebook/session cleanup, and the outstanding owner decisions recorded in
GOAL.md. Cleanup must preserve ongoing or valuable work and must not remove foreign files.

## Execution log

- 2026-12-06: read objective; completed separate source audits of picker/loading,
  delegation/memory, and Claude behavior. Started parallel implementations of catalogue,
  context workspace and durable agent-session storage. No requirement is claimed complete.


## Milestone evidence and remaining gaps (2026-12-06)

Implemented the shared usage/visibility catalogue, command aliases, durable capability
snapshots before planning, finish refusal for unused selected tools, and paged tool-contract
discovery constrained to the current agent's tools. Agent sessions now retain durable
briefs, transcript events, checkpoints and inbox messages; a replay repairs missing transcript
mirrors without re-running a finished step. Context files support folders, metadata, optimistic
versions, atomic patches, bounded range reads, indexed search and idempotent mutation receipts.
The storage foundation preserves the existing mission lease fencing.

`/agents` requires a first planned fan-out with distinct tasks. `/btw` has its own mission,
worker, budget and ledger linked atomically to its root; completion notification is once-only.
Its root notebook's current provider/tool policy applies on start and resume. Startup and
sweep recover eligible interrupted or old-created sides. Active sides block destructive
root cleanup and affected rewinds. Recent visible notebook roots carry bounded side answers
into later turns. The composer can send a side request while its lead runs. An API regression
holds the lead on an event, finishes the side, checks one root report and retry deduplication,
and then releases the lead; this is scripted runtime evidence, not an LLM quality measure.

Live provider evidence is stored in ignored `data/capability_probe/summary-*.json`:

- `102554-9fb8a3` retained three harness `UnboundLocalError` failures and two context
  failures; the harness defect was repaired before later measurement.
- `102936-670efa`: selected capability execution passed 3/3; context passed 1/3. The
  failures exposed grounding treating the algorithm name SHA-256 as a measured figure.
  A narrow standard hash-algorithm label fix retains numeric version/value checking.
- `103354-2be491`: the original context write/search/patch/read task, including version
  and content requirements, passed 3/3 after the fix. Failed intermediate patch attempts
  remain in the tool ledgers; successful answers are checked against the final reads.
- `103230-0d6d4e`, `103410-faa03e` and `103452-e360db`, with the default four-playbook
  cases, cover all eighteen current playbooks. `103702-540640` passed the capability
  case with `poolside/laguna-xs-2.1`. These bounded canaries do not establish general
  analytical quality or a thousand-call live mission.

A synthetic control-flow stress mission executed 1,001 unique child tool calls, retained
more than 500,000 characters of raw evidence, compacted repeatedly and replayed without
model or tool calls. It exposed and repaired a compactor growth bug between child parts:
the same bounded memo must survive part transitions. Measured maximum prompt lengths were
105,010 planner characters, 64,408 evaluator characters and 52,770 compactor characters.
This is a scripted SQLite/runtime stress test, not 1,001 real provider calls.

Frontend serialization tests (3) and production build passed. Rendered browser inspection
could not attach: Codex returned “Browser attachment requires a network policy. Update
the Codex desktop app to the latest version and retry.” It remains unverified; no alternate
automation was used to bypass that restriction.

Still open: genuinely independent stable-ID execution/resume for ordinary children (their
runtime still reconstructs the parent branch ledger), branch-range capacity, broad real
long-horizon model quality, rendered UI inspection, main-session terminal-status mirroring,
side-list pagination beyond its current 100 rows, and contract-drift diagnostics on resume.
The current child transcript repository is not evidence that those architecture gaps are
closed. Existing 24-child/concurrency limits are unchanged. Full acceptance is not claimed.

The live command harness initially failed to distinguish lifecycle `completed` from
`outcome.developer.status=met`; its corrected predicate also requires `done_verified`.
`data/agent_commands_probe/latest.json` preserves the original failures. Its first `/btw`
run is independently reassessed in `btw-reaudit.json`: all ten checks pass, including the
exact side canary, parent still running during the side, one durable notification, parent
inbox consumption and both missions completed/met (8 provider calls). A later attempt in
`btw-final-verified.json` checkpointed the parent at its time limit and remains a failure.

The initial `/agents` run exposed repeated invented resume IDs (`alpha`/`beta`). The
runtime refused them, but its guidance did not explain how to start new work. Resume
schema descriptions and refusal feedback now require an exact earlier ID, or an empty/
omitted resume field for new work; labels belong in `name`. A scripted bad-ID/corrected-
retry regression passes. The real-provider rerun in `agents-after-resume-guidance.json`
completed/met with both children completed, both exact canary receipts, durable child
transcripts and an integrated parent answer (13 provider calls on the Ultra model). The
model first tried `resume=auto` twice before correcting it. This proves a bounded swarm
case; independent stable-ID continuation remains open.

The final frozen offline gate passed: **4,363 passed, 6 skipped, 4 deselected, 41
warnings**, 249.57 seconds, process exit 0 (`data/agent_platform_gate_frozen.log`).
The preceding attempt retained one command-probe predicate assertion failure (4,358
passed) while its helper was being corrected. The final frozen run includes that strict
lifecycle/developer-verdict regression, all new API/recovery/cleanup tests and both
resume-guidance tests. `npm run test:mentions` passed 3 tests and `npm run build`
completed. The changed-file secret scan found no key-shaped values. Foreign workspace
files remain excluded from staging.

Read-only synthetic catalogue scaling probe (`data/catalogue_scale_probe.json`): with
100, 1,000 and 10,000 helper tools, discovery text is 22,091, 220,091 and 2,200,091
characters respectively, while loading one matched contract returns 1,144 serialized
characters in each case. Deferred full contracts work, but the discovery list itself
still grows linearly with all tools. The large-catalogue bounded-prompt requirement is
therefore open; the current implementation must not be described as solving that scale.
These are synthetic metadata measurements, not observed provider workloads.
