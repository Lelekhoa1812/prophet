# Mission 18: durable sub-agents, closed sessions, the served app, and drivers by dimension

Owner request (2026-12-06): keep the panel loop going; features merged to main are missing from the app on port 8010;
predictions do not account for indirect drivers (political, geopolitical, economic, industrial, social); sub-agents end
short ("not finished", "partly done") and sub-agent and side sessions stay "working" or "not finished" after the mission
closed. Learn how mature agents do it by reverse engineering, then repair end to end.

## What mature agents do (reverse engineered, 2026-12-06)

Notes: `research_notes/Agent loop durability/` (git-ignored).

| Question | Claude Code 2.1.304 (REA on the shipped Bun binary; carved source, medium confidence) | Codex 0.166.0 (source, tag rust-v0.166.0) |
|---|---|---|
| What ends a child's loop | end of turn, or `maxTurns` (none by default; built-in agents set 1, 15 or 200), or abort | end of turn with no tool calls; no turn cap, only a rollout budget |
| Repeated identical calls | no guard; a time-based stall watchdog ("no progress for Xs") | no guard |
| Tool results in context | kept in the child's message list; shared auto-compaction | kept; compaction at 90 % of the window keeps recent user text and a summary |
| Child at its limit | parent gets the partial text with "N-turn limit before finishing"; status stays completed | n/a (budget) |
| Statuses | completed, killed, failed | per thread; spawn, wait, resume, close |

Lessons applied: a child's work is handed back at its limit with what is missing stated, never discarded as a failure;
a repeat is answered with the result itself; status rows never outlive their mission.

## Defects found and repaired

| # | Defect (evidence) | Repair |
|---|---|---|
| 1 | 11 lanes in round 20261206-160415 ended partial on repeats after researching their brief and asking to finish; the evaluator then asked for one unreachable item (RBA Table 5.1, a blocked FRED page) and the lane re-sent the failed call | `_stall_settles`: a stalled sub-agent whose stall evaluation judged the findings enough, or which had asked to finish, ends met with the gap as limits, when its answer is written and every figure is sourced from its own calls |
| 2 | A repeat was answered with 1,500 characters of the earlier result | `REPEAT_EXCERPT` 6,000 |
| 3 | The panel showed a delegated sub-agent "Not finished" under a Done mission: its report is not a ledger step, so the panel used the agent's last evaluation verdict | `activity._session_reports` reads each agent's newest report from its session transcript, for the roster and the session view |
| 4 | Agent sessions could stay created or running after their mission ended | `store._close_agents` in `set_status` and the interruption sweep: ended missions close open agents (partial, failed, cancelled, outcome_unknown), stopped ones keep them resumable (checkpoint), never-started ones are cancelled, each with a status event saying why |
| 5 | Port 8010 serves `web/dist` from the main folder, and nothing rebuilt it when `web/` changed on main | `scripts/workflows/web_sync.py` follows HEAD in `data/webwt`, builds when `web/` changed, swaps the bundle in with two renames; runs beside the panel loop |
| 6 | A test wrote failed "boom" jobs into the app's own jobs folder on every gate run (90 found) | the test uses a temporary folder; the 90 files were removed |
| 7 | The fundamentals minimum could be met with five direct economic families | `driver_families.DIMENSION` and `dimension_gaps`: a forecast covers economic, political and geopolitical drivers, and industrial or social, wherever its domain has such families (currency gained fiscal policy); the gate lists the uncovered dimensions first. `composer.v11` adds "Drivers by dimension" with each driver's reading, source, channel, direction and whether measured |

API audit (all 37 GET routes on 8010 with real ids): no errors, no route slower than 1 s, every path the web code builds
has a route.

## Round 20261206-180816 on db557cc (first live measure)

AURATE, EPL, SPX done_verified; GOLD partial, blocked by the new dimension rule (no geopolitical driver researched), which is
the gate working. 31 sub-agents. Agent sessions: none left running or created under a finished mission (all completed or
partial), so repair 4 holds live. Findings and repairs (second commit):

- 10 lanes still ended partial on repeats. 9 had never asked to finish (5 to 12 successful calls, then the same fetch again),
  so `_stall_settles` rightly left them partial. The common loop was a lane guessing addresses that answer 404 (RBA pages)
  and re-sending them with other queries: the refusal said "choose another page" and named none while the lane's own search
  results already held working pages of the same site. A dead-page error now lists up to six same-site addresses from the
  agent's earlier results (`_known_pages`).
- 19 of 19 met agents with lead-set `done_when` returned no criteria marks, so each read `incomplete`. `criteria` is now
  required in the evaluator's schema whenever the lead set `done_when` (`sub_eval_schema`).

## Open

- Measure the next panel rounds: lane met share, partial reasons, dimension coverage in answers.
- Workspace use in live runs (Mission 17, 3d): still zero rows.
- EPL round time (69.6 minutes with 21 lanes).
