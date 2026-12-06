# Mission 16: orchestration, durable lanes and the Markdown workspace

Opened 2026-12-06. It refines what Mission 15 ([AGENT_PLATFORM_MISSION.md](AGENT_PLATFORM_MISSION.md)) shipped, under the
owner's three features: skills and tools orchestration, sub-agent delegation with durable sessions, and a file writer
with dynamic context. Every claim below is either measured on stored rounds or read from the products' own sources. The
research notes sit in the git-ignored `research_notes/Agent delegation memory and tools/`; the facts this mission relies
on are restated here so the record stands alone.

## Evidence that set the order

Lane survey of 69 sub-agents across the stored panel rounds (script kept with the session, numbers measured):

| End of the lane | Lanes | Median own calls | Median successful | Median findings |
|---|---:|---:|---:|---:|
| Met | 4 | 17.5 | 11.5 | 5 |
| Repeat stop, pivots spent | 40 | 16.5 | 10 | 0 |
| Finish refused twice | 23 | 16 | 13 | 3 |
| Out of steps / other | 2 | | | |

- 36 of the 40 repeat-stopped lanes re-sent the tool batch 97 had withdrawn: 71 unknown-tool errors.
- 22 of the 23 twice-refused lanes were refused for data that does not exist yet or cannot be read ("not yet released",
  "PDF 404", "403 on every primary domain"); only one refusal named a step the lane could still take.

## Reference mechanisms (read from source and documentation)

- Claude Code: skills are listed by name and description, bodies load on invocation and are re-attached after
  compaction; sub-agents start with fresh context, can be resumed by id, and a sub-agent at its turn limit hands back its
  partial text rather than nothing. `/btw` answers a side question without tools and is kept out of the main history.
  Auto memory loads the head of `MEMORY.md` (first 200 lines or 25 KB) each session and topic files on demand. Edit needs
  a unique match or `replace_all`.
- Codex CLI: `apply_patch` matches in four passes (exact, trailing whitespace, surrounding whitespace, punctuation
  normalised); `AGENTS.md` is re-inserted after compaction; multi-agent depth is 1.
- OpenCode: a sub-agent task returns a session id at once and posts its result later; edit falls back to normalised
  matches and reports the closest lines on a miss.
- A2A v1.0: task states are submitted, working, input-required, completed, canceled, failed, rejected and auth-required.
  There is no partial state: an incomplete result is a completed task whose artifacts say what is missing.

## Changes

### FEAT 3: durable Markdown workspace (`runtime/context_workspace.py`, `tools/context_tool.py`)

- Three spaces: mission (per mission, per agent scope), notebook (`nb:<id>`, shared by every mission of a notebook) and
  project (shared by all). Persistent spaces take scope `shared` only. Deleting a notebook purges its space.
- Typed documents with folders and templates: research, findings, decisions (ADR), plans, missions, learnings and
  runbook (commands and files that work).
- Edit tools: write, append, patch (`{old, new, replace_all}` with the four Codex passes, then the closest lines on a
  miss, nothing written), delete, move, history, read_version and revert. Twenty versions are kept per file; numbers keep
  rising after a delete. Every mutation is fenced by the mission lease.
- Search: `grep` (regex or literal, glob filter, context lines, content/files/count output) and `glob`.
- Survives compaction and delegation: a `Tool.context` callable renders a bounded index (each space's `MEMORY.md` head,
  then files with descriptions, then how many were left out) into every planner turn, rebuilt from storage each turn and
  never stored in the ledger. Sub-agents get the same index.

### FEAT 2: lanes that keep working (`runtime/goal.py`)

- A repeated call is answered with the start of the earlier result (1,500 characters), not only a step number.
- One answered repeat is no longer a stall. The stall is `SUB_REPEAT_RUN` (2) repeats with no new successful call
  between them, and pivots are counted since the last progress, so a lane that finds something earns its allowance back.
- Batch 97's tool withdrawal is removed. Stored histories that hold a `withdrawn` record still honour it, so they replay
  alike.
- A refused sub-agent finish must name an `untried_step` (tool and query). A refusal naming a call already made is met
  with limits at once; a refusal naming none sends the lane back once and is met with limits on the second. The lead sees
  `limits` beside the report. A named step still to try keeps the two-refusal partial rule, and the refusal tells the lane
  that step.

### FEAT 1: names and loading (`skills/`, `catalogue.py`, `tools/opendata_tools.py`)

- Skill ids are snake_case of at most three words (`choose-model-by-backtest` became `choose_model`). Each file keeps
  its readable `title` and its old id under `aliases`; `skills.canonical()` resolves old ids for stored links, ledgers,
  mentions and the API.
- `list_open_data_sources` became `open_data_sources`; `TOOL_ALIASES` in the goal loop maps the old name.

## Done-when tests

| Test | Proof |
|---|---|
| Notebook space carries to later missions; project space to every notebook; mission space stays isolated | `test_workspace_spaces.py` |
| History, delete, revert and move keep version numbers rising | `test_workspace_spaces.py` |
| Fuzzy patch passes, closest-lines hint, replace_all, nothing written on a miss | `test_workspace_spaces.py` |
| The index reaches the planner prompt and stays within its bound with its overflow line | `test_workspace_spaces.py` |
| A lane repeating with progress between is not stopped; no tool is withdrawn | `test_subagent_durability.py` |
| A lane that only repeats ends partial after its pivots | `test_subagent_durability.py` |
| A refusal with no step left is met with limits | `test_subagent_durability.py` |
| Skill ids are short snake_case and old ids still resolve | `tools/test_skill_tool.py` |

## Open

- Measure the lane outcome mix on the next panel rounds against the table above. Target: repeat stops and refused
  finishes no longer the main ends of a lane. Not yet measured.
- Brief schema (`done_when` with evidence kinds, scope, budget, `return_as`) and a per-criterion report with the A2A
  state mapping.
- Mission 15 carry-forward: an independent stable-id child runtime, discovery size growing with the catalogue, rendered
  UI inspection, terminal-status mirroring, side-list pagination, contract drift on resume.
- Tool groups declared on every tool spec rather than in the catalogue's override table.
