# Sub-agent lifecycle: what a shipped agent does, and what Prophet adopts

Status: working reference, batch 96. Read with `GOAL.md` (the audit log) and `ARCHITECTURE.md`.

## Method and limits

- Target: the installed Claude Code CLI, version 2.1.304 (`/opt/homebrew/Caskroom/claude-code/2.1.304/claude`), a Bun
  standalone Mach-O arm64 binary with 2,729 embedded modules (REA `inspect_artifact`, format `bun-standalone`).
- Evidence used: the binary's embedded strings (174,807 lines, `strings -n 30`) and the constants next to them. The REA
  inventory page read was the first 64 of 5,206 entries, sorted alphabetically, and held no CLI module. No module was
  extracted and no control flow was decompiled. The findings below are therefore about text, defaults and limits, not a
  verified call graph.
- Each finding is labelled: **Observed** (a string or constant in the binary), **Inferred** (a reading of the observed
  text, not confirmed in code), or **Unknown** (not settled by this method).

## Observed in the binary

1. **Briefs.** A sub-agent that is not a fork "starts with zero context". The parent's brief must say what it is trying to
   do and why, what has already been learned or ruled out, and the scope: "what's in, what's out, what another agent is
   handling".
2. **Fork or fresh.** A fork inherits the parent's context and shares its prompt cache. For a background fork the parent is
   told not to read the output file mid-flight ("Don't peek"): it waits for the completion notice.
3. **Continuation.** A finished agent returns an agent id. The parent can send it a follow-up with a 5-10 word summary
   ("to continue this agent"). The agent's transcript is recorded message by message, so a continued agent keeps its history.
4. **Return.** A completed agent returns its content. Empty output becomes the text "(Subagent completed but returned no
   output.)". An unexpected result status is an error (`subagent_unexpected_result_status`).
5. **Workflow sub-agents** (a separate mode, used by scripts): the answer must come through one call to a schema-bound tool,
   called exactly once. Free text is ignored. A failed validation returns the error and the agent calls again with a
   corrected shape.
6. **Limits and defaults.**
   - Spawn depth: 3 (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`, or a growth-book value). At the limit the agent is told to do
     the task itself.
   - Concurrent sub-agents: 20 (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`). At the limit the agent is told not to retry.
   - Per-session cap: `CLAUDE_CODE_MAX_SUBAGENTS_PER_SESSION` exists; its default was not found in the strings.
   - Turns: an agent definition may set `maxTurns` (API round-trips), unset by default. Its stop message is "Reached maximum
     number of turns".
   - Stall: an async agent's stall timeout defaults to 300,000 ms, or 600,000 ms when the stream watchdog is off.
     `CLAUDE_ASYNC_AGENT_STALL_TIMEOUT_MS` overrides it.
7. **Retries.** Provider retries are reported as `subagent_retry` progress frames (attempt, max retries, delay, status, category).
8. **Stop.** A stopped agent that is still completing "cannot launch new agents".

## Inferred (not confirmed in code)

- Continuation by agent id is how an interrupted sub-agent resumes without re-running its brief. Prophet already resumes a
  lane (`_brief(..., resumed=True)`), so this is parity, not a gap.
- Turn and concurrency caps bound fan-out. Prophet bounds lanes by steps, repeat stops and pivots instead.

## Unknown

- What the stall handler does after the 5-minute timeout (stop, notify, or resume).
- The default per-session sub-agent cap.
- Whether an ordinary (non-workflow) sub-agent is forced to a schema-bound final answer or returns free text.

## Mapped to Prophet, measured

- **Repeat loop (round 20261205-080945, AURATE, lane a2).** The lane sent `web_fetch` with the same arguments as its
  step 19 five more times (steps 23, 24, 25, 27, 29). Each was answered with the repeat note, not run again. The stall rule
  needed three identical outcomes and then up to two pivots, so the lane used its steps before a partial report. Its own
  report read: "it kept repeating the same step (web_fetch at step 23)".
  - **Change (this batch):** `runtime/goal.py`, lane loop. A sub-agent's first refused repeat now counts as the stall and
    brings the pivot at once. A rejected repeat is not charged, so the existing rule keeps it. Test:
    `test_a_sub_agent_is_turned_back_at_its_first_repeat_not_its_third` (fails on the old code, passes on the new).
- **Scores hide the lanes.** The same round reached `done_verified` for AURATE, GOLD and SPX while sub-agent briefs were met
  in 0 of 5 lanes each (EPL met 1 of 4 and was `partial_unverified` on one figure, `1.08`). The strict gate reads the lead's
  verdict, not how many lanes met their brief. Making the gate count lane briefs is a change to the ship criterion, so it
  waits for the owner's decision.
- **Brief scope.** `_brief` states the task, return shape, boundaries and how to use notes; lane briefs now also name each sibling's lane ID,
  name and task under `Other lanes cover:`. The focused test verifies both sibling tasks and IDs. The next live round still needs an audit
  for duplicated lane tasks before this item is closed.

## Build list for the next batch (ranked)

1. Measure: count `repeat_stop` and met lanes per round, on the same panel, before and after batch 96 (done when two rounds
   on the new commit are audited against the 15-per-round baseline in `GOAL.md`).
2. Brief: implemented in batch 106; done when a unit test shows the sibling list in a lane's brief and a round shows no duplicated
   lane task. The unit test passes; the next live-round audit is pending.
3. Gate: report lane brief met share next to the verdict (done when it is in `record.json`; the gate change itself is the
   owner's call).
