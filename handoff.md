# Handoff: Prophet quality delivery, session of 30–31 December 2026

_Written: 2026-12-31 (UTC+11). Read `takeover.md` for the ordered next steps. The 29 December handoff that this file
replaces is in git history (`git show 058e695b:handoff.md`)._

## Goal (closed by the owner on 31 December, with known gaps in takeover.md section B)

Continue Prophet quality delivery until it can be handed over: agentic research on non-direct factors, UI/UX, data
analytics and TimesFM control audited, harder research missions run, rigid process gates cut while fact checks stay,
TDD with ADR, DoD and TODO logs, owner asked before critical decisions.

## Session rules from the owner (30 December)

- Sub-agents use `haiku-5-5` only.
- Use NIM, FreeRouter and the other providers with keys from `.env`.
- Run in the continuous-refine-loop and ask the owner through AskUserQuestion for every owner decision.
- Commit and push straight to `origin/main`. No co-author trailers.
- Standing: do not touch port 8010, `data/panel_loop/`, launchd `com.prophet.panelloop` or the owner's SharePoint. Do not
  deploy, move the 15 % TimesFM bar or enable fast mode. Never print keys or `.env` values.

## State

- `main` matches `origin/main`; `git log` has the latest commits.
- The console on port 8010 was rebuilt once on 31 December (`scripts/workflows/web_sync.py --once`). Nothing keeps it
  rebuilt: run that again after a change under `web/`.
- No test server or test job of this work is running, and its test ledger is removed. The panel loop is running on its
  own.
- The Mac restarted twice on 31 December and cleared the temporary folders. Keep anything needed later under `data/`.

## What changed

The full list, with the test for each fix, is the TODO log in `docs/prophet/DELIVERY_DOD_20261230.md`. In short:

- Model fallback comparison finished and judged (`docs/prophet/FALLBACK_COMPARISON_20261229.md`).
- A run answers with a partial answer after 90 minutes of working time; panel loop questions carry no limit.
- Deleting a notebook no longer holds the ledger's write lock for minutes; a locked run is resumable.
- TimesFM's returned values are stated to the writer and the final check.
- The baseline check blocks only when the backtest says the simple rule is clearly better.
- Repeated dates need a stated method (mean, last or sum); partial periods, mixed percentages and dotted thousands fixed.
- Mission responses are compressed; the response fields did not change.
- 31 December: reported calculation errors are stated to the writer and final check; search scores no longer support
  figures; two false alarms fixed; lagging fixtures no longer replayed; driver rows mark unfound figures; advisory notes
  for year totals stated per quarter and for unread links; every backtest writes a window table; scenario
  probabilities are logged for scoring (a person enters the outcome).
- 31 December, after a live check: a sub-agent's report loses the lines with figures its own tools never printed; a note
  when a question asks for period averages and month-end values were used; the writer and final check are told each
  period's range, an unfinished last period and the dates the backtests tested.
- 31 December, after a second live run: trimming is by sentence and keeps figures given in the sub-agent's task; an
  uncalibrated or untested range is stated; the accuracy paragraph names the delivered line; tool catalogues no longer
  count as readings.
- 31 December, after a third live run: a forecast answered without TimesFM says so; after three refused requests for
  sub-agents in a row, the next step is not offered them.

## Owner decisions (30 December)

- Model order: keep 550B, then 120B, then GLM 5.3 Flash. The 550B answers again.
- No hosted CI. Compression is enough for response size. Two values on one date need a method.
- Two old panel missions deleted and their questions run again.
- Answer at 90 minutes; panel loop exempt. State TimesFM's values, no block. Baseline blocks only if clear.

## Owner decisions (31 December)

- State the failed calculations. Do a short research pass and build its gaps 1 to 4. Review a corpus sample. Mark driver
  rows whose figures are not found.
- After the live check: remove unprinted figures from sub-agent reports, add the month-end note, state the three facts.
  Rebuild the old console once.
- After the second live run: trim by sentence and keep task figures; state an uncalibrated range; design a stricter figure
  check, then, on its measured results, keep the current one.
- Run a third live mission before closing. After it: say in the answer when TimesFM was not run; pause sub-agents for one
  step after three refusals (amends the 28 December choice only that far).

## Gotchas

- The ledger `data/prophet.sqlite` is shared by every API process, the panel loop's included. Every API process marks
  lapsed-lease runs as interrupted, so a test server can mark a panel run.
- Delete many notebooks only between panel rounds (see the disturbance note in the delivery log; mechanism not proven).
- A test server needs `PROPHET_API_PORT` set; without it the default is the panel loop's port.
- The panel loop restarts its API when `main` moves. Once it logged "the API did not come up" and then recovered.
- Editing `contracts.py`, `prediction_quality.py`, `grounding.py`, `goal.py`, `driver_quality.py` or `market_block.py`
  changes the corpus check set.
- The gate takes 25 to 55 minutes on this Mac.
- A test server for a live check: set `PROPHET_HOME` to its own folder under `data/` and `PROPHET_API_PORT`, and point
  any script at it with `PROPHET_API` (without it, scripts talk to port 8010).

## Evidence (git-ignored, keep)

`data/evidence/cmp_20261229/`, `data/evidence/research_20261230/`, `data/evidence/live_20261231/`, loop journal `.goal-loop/journal-delivery-20261229.jsonl`.
