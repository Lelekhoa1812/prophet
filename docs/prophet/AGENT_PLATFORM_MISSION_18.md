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

## Round 20261206-194609 on 04b7d65 (second live measure; synthetic-free, measured on the live app)

AURATE, EPL, SPX done_verified; GOLD partial, blocked by two answer checks. 47 sub-agents, 34 met (0.72), 11 repeat-stopped, 2
other, none without a usable report. Criteria marks: every met agent whose brief carried `done_when` returned marks. Agent
sessions under finished missions: none open. SPX took 80.7 minutes (14 lanes), the longest round of the day.

- 11 repeat stops: web_fetch 7 (four on an address that had answered 403 or 404, three of those re-sent with `render` set,
  which does not change the address), web_research 3 (one lane sent the same four `site:` queries in new order 16 times and
  every call returned the same pages), download_web_data 1. The same-site list from 04b7d65 did not stop them: it reached
  only 404s, and 403 refusals (CBO, a bot wall) were not covered. A 403 or bot-check refusal now gets the same list, says
  when the site refuses automated reads and none of its pages appeared in the results, and says that `render` is refused
  too (`_dead_page_help`).
- GOLD: the answer said "96% probability of Fed funds above 4% by Jan 2027 (thin volume)" where only a thin market quoted
  that threshold, and "dropped to keep total ≤ 1" about scenario weights. `answer_market_price` could replace a wrong figure
  by a liquid price but not remove one with no liquid price; it now does. `answer_total_withheld` read a probability bound
  written as "total ≤ 1" as a total of the measure; it no longer does.
- The scenario set in that answer was two weights summing to 1.0 (11.7 % recession, 88.3 % "higher rates") with a base case of
  0 %. `scenario_forecast` now refuses a total above 0.95 (`MAX_SCENARIO_TOTAL`) and says that a scenario holding nearly all
  the weight is the base case the base forecast already carries. The 5 % floor is a judgement, not a measured value.

Console audit on the live app (same session): a tab left on a deleted notebook sent 500 activity requests that answered 404
(pollers now stop on 404/410, `ApiError`); Settings took up to 11.7 s each time its 60 s data-size cache lapsed (297,000
files under data/), and the composer's model list waits on it (now stale-while-revalidate, `_data_bytes_soft`); a `/btw`
side request on a finished mission completed in one minute with a grounded answer and a closed agent session. The AURATE
answer put "Market pricing" under the Industrial dimension and said the markets agree with a forecast that rose while the
bank-bill forwards dipped then rose: `composer.v12` defines each dimension and says that market pricing is not a driver, and the
market sentence now asks for matching direction before it says "agrees".

## Round 20261206-214221 on 05c9e4a (third live measure)

AURATE, EPL, GOLD done_verified; SPX partial, blocked by `fundamentals_covered` (no political or geopolitical driver traced:
the dimension rule working, the lead did not recover inside its allowance). 26 sub-agents, 16 met (0.62), 8 repeat-stopped, all
26 with a usable report. Three rounds on db557cc, 04b7d65 and 05c9e4a gave lane met shares of 0.5 to 0.73, so the notes and
lists did not move it: AURATE and EPL lanes still re-fetched 404 addresses with the same-site list in front of them, and some
lanes repeated an identical sandbox_python cell. A lane stopped for repeating that had made at least four calls of its own
now gets one more part with its dead ends named (`_stall_resume_note`, `SUB_STALL_NOTE`), as a parent resumes a child by id
in Claude Code; it shares the one further part a lane already gets when its allowance runs out (`SUB_CONTINUES`). Not yet
measured live.

## Round 20261206-233057 on ad03cbe (fourth live measure, first with the stall resume)

AURATE and EPL done_verified; GOLD partial (`blocked_by_check`) and SPX partial (`unverified_figures`: "10,890"). 33 lanes, 20
met (0.61). The stall resume fired on seven lanes and none of them finished: each sent the same call again in its new part (a1
re-read the same FRED page with identical arguments; f3324b a4 re-ran a cell that raised NameError on `pl`). The resume is kept
(it costs a few steps and gives the lane a way out) but lane met share is not the lever; the mission-level failures are.

- SPX: the lead called `scenario_forecast` with `goal`, which the tool refused, then finished three times with 0 of 2 scenario
  runs. The tool now reads and drops `goal` and `target`. The last band edge printed as 10887.7151 was written as 10,890;
  `grounding.fix_rounded_figures` writes the printed figure to the unit when exactly one printed number lies inside the claimed
  rounding, before the check and after the repair rewrite.
- GOLD: `risk_regime` had read the GPR with its percentile, and the geopolitical dimension still showed no traced research.
  A dated GPR reading now counts as the geopolitics family read (`_read_families`), like a driver_scan row counts as tested.
  Not a test against the target.

## Round 20261207-002346 on ad03cbe (fifth measure; started before cfa450e)

AURATE, EPL, SPX done_verified; GOLD partial (`market_probability_traced`). The harness's own demotion of a "market" scenario
to judgement left its evidence empty (the only evidence was a Kalshi "Recession this year?" price for an event written
"within 2027"), scenario_forecast refused it ("evidence must name the tool output"), and the unmatched market label stayed the
newest successful run. `market_source_fix` now gives a demoted scenario a plain evidence sentence when nothing is left.

## Round 20261207-012139 on 4990a1d (first with cfa450e)

AURATE, EPL and GOLD done_verified (GOLD was blocked in the two rounds before; the GPR reading now covers geopolitics). SPX
partial, stalled: a lane had saved `series_prepared.json` with the source id "official_series" and the Shiller address the harness
had fetched and recorded, and the lead's `backtest_series` was refused six times with "needs id"; it changed the id in its own
call, where it is not read (the file's provenance block is). `check_provenance` now keeps a recorded address under the next free
`S<n>` when the id is a label such as a tool name (a missing id and an unread address are still refused), and the refusal says the
id lives in the file's own provenance block.

## Round 20261207-022637 (on 60c6b26)

GOLD and EPL done_verified. SPX and AURATE stopped partial_unverified (stalled; AURATE also blocked_by_check).

- SPX: the harness had already saved a valid series file (official_series). The lead then ran eight cells to re-save it, each dying
  on `save_series(values=, measure=)`: an unexpected keyword. Repair: `save_series` accepts `values=` (same as `series=`), `measure=`
  and `unit=` (written into the provenance block).
- AURATE: eight cells indexed the Series returned by `load_series` as `s['series']` (`KeyError: 'series'`). Repair: the sandbox error
  hint says what `load_series` returns, what the JSON keys are, and that a valid file is passed on as source {run_id, file}, not re-saved.
- Not measured live yet. The answer_causes_cited block on AURATE ("kept as genuine policy moves") is a separate repair-loop outcome to watch.

## Round 20261207-100906 (on cd3203e): the three unverified causes from the handoff

Rounds 082217, 092244 and 100906 on `cd3203e`: AURATE and GOLD passed in the last two, EPL stalled once, SPX ended `blocked_by_check` in all
three. The stored reasons exist only for the two partial missions still in the database (`cf4f8621` SPX, `c598d2d2` EPL); the older
missions (including AURATE `62444e22` of round 022637 and every mission of rounds 082217 and 092244) were removed by the notebook clean-up,
so their `blocked_by_check` reasons cannot be read any more. Each repair below is tied to what the stored rows show.

- **SPX `answer_market_price` (`cf4f8621`).** Reason: the driver table row "Polymarket 66.5% (by Dec 2027)" is "not a stored
  prediction_markets price (the stored prices include 96.5, 71.9, ...)". The 66.5 is a stored price: sub-agent call at step 22205719
  (`prediction_markets`, "Russia x Ukraine ceasefire agreement by December 31, 2027", yes 0.665, bid 0.66, ask 0.67). The check's price pool read
  only the lead's own calls (`market_block._events` walks top-level tool entries), so a price printed by a sub-agent was "not stored", though
  grounding already reads a sub-agent's evidence. Replaying the stored answer against the stored calls reproduced the block. Repair:
  `market_block.all_events` walks sub-agent evidence (every snapshot, no de-duplication by address) and the sentence-level check
  (`contracts._market_sentence_percents`, via `_market_prices(obs, subagents=True)` and `_market_spreads`) reads it. The label-pairing
  checks stay on the lead's own calls: with the sub-agents' contracts a label such as "Ukraine" or "US" (outcomes of other contracts) would
  claim any line that names the country (first attempt, caught in the replay: "gives 66.5% for Ukraine as a market price"). A figure no
  call stored is still blocked. Test: `test_subagent_market_prices.py`. Not decided by this repair: whether the rows' wording matches each
  contract (the table also printed "96.2% (by Jun 2027)" under Middle East escalation, a Netanyahu-out price); that is a semantic check no
  rule here makes.
- **EPL `simulate_season` "source needs run_id" (`c598d2d2`).** Five lead calls (steps 23, 26, 32, 64, 70) were refused with the same
  sentence. They passed `fixtures`/`results` as `{"file": "in/epl-2026-GMTStandardTime.csv", "run_id": "2"}` (a file `download_web_data` landed;
  `2` is not a run) and `history` as `{"file": "https://football-data.co.uk/mmz4281/2526/E0.csv"}` (a season address, no run). The refusal named
  neither the argument nor a form that works. Repair, three parts: (1) `sports_tool._named_text` reads a `{file, run_id}` whose `run_id` is not
  a 32-character id as what its `file` names when that is a football-data season address or a file the mission holds (an `in/` prefix is
  stripped); (2) `series_io.run_id_refusal` says which argument, what it had, and the form `{"run_id": "<32 hex>", "file": "out/<name>"}`, that
  the id is the one a `sandbox_python` result returned, and that a downloaded file is named as plain text; (3) `goal._run_id_help` appends to
  that refusal the mission's own runs and the `out/` files each wrote, newest first (derived from the stored history, so a replay writes the
  same text). Test: `test_simulate_season_run_id.py`.
- **AURATE `answer_causes_cited` ("kept as genuine policy moves", round 022637).** Decision: yes, rewrite automatically; the harness already
  does (`grounding.drop_uncited_causes` turns the clause into "(cause not established)", `MECHANICAL_FIXES`), on the finished-answer and
  gap-answer paths. The round's reasons were `blocked_by_check` plus `stalled`: the stalled-exit path (`goal.py`, "claimsstall") checked the
  answer, asked the composer once, and shipped what still failed, with no mechanical fix. Mission `62444e22` is no longer stored, so the
  exact sentence is not replayed; the phrase family was run against `drop_uncited_causes` (the stored-phrase case is removed). Repair: the
  stalled path applies `_mechanical_pass` (the fixes stored data alone gives, then the check again) after the rewrite and after the figure
  repair. The same pass now covers every `MECHANICAL_FIXES` claim on that path, not only this one. Test:
  `test_stalled_answer_mechanical_fixes.py` (fails without the change).
- **Not measured live yet.** None of the three has run in a panel round on a sha that contains it. The strict gate streak stays 0.

## Round 20261207-131450 (on 33a2f75: first live round with the centre gate) and the repairs after it

- Result: AURATE and GOLD partial (`blocked_by_check`, `unverified_figures`), EPL and SPX `done_verified`. Live measure: 2 of 4.
- GOLD `5a07c4e9`: three `scenario_forecast` calls cited kalshi.com, matteoiacoviello.com and biznes.pap.pl. No call of the
  mission had returned them. `check_scenarios_traced` ran only at finish, so the forecast was built on them first. Repair: a
  scenario shift that cites nothing the mission returned is refused at the call, and the refusal lists the sources the mission
  did return (`prediction_quality.scenario_evidence_refusal`, `goal.py`). Commit `c0a31aa`.
- GOLD `5a07c4e9`: "Regime break: Series truncated at December 1971" was read as a level-shift date by
  `grounding.claimed_shift_dates`. The scan's breaks (1979, 2009, 2020, 2025) were listed correctly beside it, so this was a
  false positive. Repair: truncation and sample-start notes are coverage, not shift dates. Commit `c0a31aa`.
- AURATE `272fc4c3`: one of industrial or social was enough, so the mission had no social research, and it applied 1 of 2
  scenarios. Repair (commit `177fd5c`): industrial and social are each required when the domain has families for them. The
  dimension lanes dispatch one researcher per uncovered dimension.
- Gate: 4516 passed, 6 skipped.
- Not measured live yet: whether planners recover from the call-time refusal or keep citing unreturned sources; the social
  dimension's effect on AURATE and GOLD.

## Round 20261207-141948 (on 177fd5c) and round 20261207-153258 (on 5dc1fe3)

- 141948: AURATE and GOLD partial, SPX partial (`unverified_figures`), EPL done. Live measure: 1 of 4. The stricter
  industrial-and-social rule (`177fd5c`) failed AURATE and GOLD because their dimension researchers recorded findings that cited
  pages they had not fetched; `driver_state` dropped those findings, so the dimensions stayed uncovered. Repair: a `driver_map`
  record that cites an unprinted source is refused at the call, naming the sources the mission returned
  (`prediction_quality.driver_evidence_refusal`, `goal.py`). Commit `ebf41c9`. SPX's partial was a different claim: an
  equal-weight combination presented as sound while the backtest ranked drift ahead of TimesFM (not repaired; open).
- 153258 on 5dc1fe3 (includes the scenario refusal `c0a31aa` and the social rule, not the driver refusal): all four
  `done_verified`. Live measure: 4 of 4. Social content appears in AURATE, GOLD and SPX answers; EPL is a sports table.
- Not measured: the refusals did not appear in the stored steps of these missions. Rejected calls may not be persisted there,
  so whether planners recovered from them is still unknown. The ship gate needs three consecutive 4/4 rounds on a sha with
  every repair; `153258` is one, and the next rounds on `ebf41c9` are the rest.

## Round 20261207-172038 (on ebf41c9) and round 20261207-181908 (on bf5db82, EPL repaired after it)

- 172038 on ebf41c9: AURATE and EPL `done_verified`; GOLD and SPX `partial_unverified` (`blocked_by_check`; GOLD also
  `unverified_figures`). Live measure: 2 of 4. `rounds.jsonl` does not name the check per mission; the stored answers do.
  The SPX combination defect (equal weights presented as sound while the backtest ranked drift ahead of TimesFM) is still
  open and is the likely SPX block.
- 181908 on bf5db82: EPL `partial_unverified` on `league_claims_match_fit`. The check was a false positive. The answer
  (mission 669a30a1) lists "A forecast that incorporates market prices" under "What is not established", with 0 priced
  matches in the simulation; the check read that bullet as a claim of use. An earlier note in this log said the answer
  claimed xG and market use: that was wrong. Repair: `prediction_quality._claim_sentences` skips lines under a heading that
  names a gap or says "not" (`_NEG_HEADING`), so a claim under a normal heading is still checked. A mechanical sentence
  dropper was considered and rejected: it would have deleted the honest bullets. Test:
  `test_a_bullet_under_what_is_not_established_is_not_a_claim_of_use`.

## Round 20261207-193654 (on 38d1506) and the repairs after it

- 193654: AURATE partial (`not_settled`), EPL partial (`blocked_by_check`), GOLD `done_verified`, SPX partial (`stalled`). Live measure: 1 of 4.
- EPL: the league-claim false positive is gone (the answer now says what was fitted on). The block moved to `fundamentals_covered`:
  the check named four sports families, but `dimension_gaps` returned none for a sports table, so no lane was sent for them.
  Repair: each uncovered sports family is its own gap (`research/driver_families.py`).
- SPX `stalled`: a planner read the save_series file with `series_data['values']`; the file holds 'series' and 'dates'. The stall
  came from that one mistake repeated with small changes, and the probe named no loader. Repair: a KeyError from a cell that read a
  file with json.load now names `pl.load_series` (`goal._hand_parsed_file_hint`).
- SPX lanes: the political, geopolitical, industrial and social researchers finished with no driver_map record; one said it would
  record each family and stopped. Repair: one retry per dimension lane that recorded nothing (`goal._dimension_step`).
- GOLD (21:03 round, partial on `answer_measures_match`): the outlier regex crossed ")" and "," and read a censoring plateau share
  (1.2%) as an outlier share. Repair: the gap never crosses a bracket or a comma (`contracts._OUTLIER_CLAIM`).
- RBA (19:36 round, `223ad643`): the finish reviewer rejected the answer's 4.83% headline as contradicting "4.35% on 2026-11-30".
  The stored series and the sandbox output both give 4.83 on that date; 4.35 appears only on July and August rows. Judged a
  reviewer false positive. Open: a finish refusal should be checked for value-and-date pairing against stored results before it
  ends a mission; a plain figure check would not catch this case.

## Open

- Measure the next panel rounds: lane met share, partial reasons, dimension coverage in answers.
- Workspace use in live runs (Mission 17, 3d): still zero rows.
- EPL round time (69.6 minutes with 21 lanes).
- Measure whether the 0.95 scenario total refuses sets that the planner then fails to repair (extra lane or lead steps).
- web_research lanes that re-send the same family with reordered queries (AURATE a4, 16 calls): every call returned unrelated
  pages for `site:abs.gov.au` queries. The research digest now carries `site_misses`: each site asked for that gave no source,
  with the advice to read an address on it with web_fetch (`_site_misses`). No primary-page registry exists for Australian
  activity indicators (GDP, retail trade, PMI), so round 0 reads nothing; each page would need its URL measured first.
