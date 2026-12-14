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

## Rounds 20261208-162912 to 20261209-072935 (on 2664800) and the repairs after them

Live measure per round on `2664800` (from `data/panel_loop/rounds.jsonl`): 162912 2/4, 180949 2/4, 203641 2/4, 224557 2/4,
013355 4/4, 034555 2/4, 052218 3/4, 072935 1/4. One 4/4 round, not followed by two more: the ship gate is not met. Only the
072935 missions were still in the working database, so the causes below are from that round; earlier partials in the window are
known only by their reason codes (`blocked_by_check`, `unverified_figures`). The AXION SharePoint guidance was not consulted.

- GOLD `8df665f9` (`fundamentals_covered`, industrial dimension). The research was done: lanes a13 and a16 read central bank buying
  (WGC Q3 2026 net purchases 321 t) and mine supply (Metals Focus 3,800 t for 2027). The lead's last `driver_map` record carried both
  findings and three benchmarks written `{name, target, what, evidence}`; the tool refused the whole call on benchmark 1 ("value
  must be the forecast it states"), so neither finding was stored. Repair (`tools/fundamentals_tool.py`): each finding and benchmark
  is parsed on its own; a bad item is named in `items_not_recorded` and the rest are stored; a call is refused only when none of its
  items is valid. A benchmark's institution and figure are read under `name`, `institution`, `target`, `forecast` and the like
  (`normalise_benchmark`, also applied in `prediction_quality.ground_benchmarks`).
- SPX `4f531250` (`answer_shift_dates_match`). "Scenario: -25% level shift if recession starts Jan 2027." was read as a level
  shift placed in 2027 against the scan's breaks (1996-11, 2017-01, 2020-11, 2024-02). A checker false positive. Repair: a
  conditional or scenario sentence places no shift on the past (`grounding._CONDITIONAL_SHIFT`), and a shift dated after today is
  never a scan claim (`contracts._scan_contradictions`).
- EPL `aa7026ea` (`answer_team_probability`). "any top-six club breaching the 115% red threshold" (the squad cost ratio rule) under
  Man City's lines was read as City's probability. A checker false positive. Repair: a line about any club names no single club,
  and no figure above 100% is a probability (`contracts._team_probabilities`).
- EPL `aa7026ea` (`unverified: 0.196`), a real defect behind the false positive: "beat equal weights on RPS at every cut (e.g. after
  MD 19: 0.196 vs 0.203)". No call stored either score; the backtest held Dixon-Coles 0.2153 and equal 0.2282 over all matches. 0.203
  passed the figure check only because a team's `defence_sd` was 0.2034. Repair: `contracts._scores_match` (block,
  `answer_scores_match`) reads an RPS or Brier figure against the stored scores of that name only.
- AURATE `05825a67` (`done_verified`, a defect that passed). "Driver scan tested 10 families; two were adopted as covariates
  (trimmed-mean inflation, commodities ...). The rest were ... not adopted" while the stored scan adopted none of 11 drivers and the
  code-written block below it said so. The "not" of the second sentence excused the whole line. The commodities row also carried the
  inflation driver's verdict: the earlier mechanical fix matched "inflation" in the row's channel cell. Repair
  (`runtime/driver_quality.py`): claims are read one sentence at a time; a claim of adoption that names no scored driver is false when
  none was adopted, and the line is rewritten whole; a table row is matched on its leading cells (dimension, driver, reading), not on
  its channel.
- SPX `4f531250` (found in the scenario arguments, not a stop reason): the lead sent `shift {"kind": "level", "value_pct": -0.25}`
  for a recession it described as a "median drawdown ~25-30%", was refused four times with "the shift must be a number", then sent
  `shift -0.25`: a quarter of an index point on a level near 8,000. All five scenarios moved the index by under 0.01% while the
  answer said "-25% level shift if recession". Repair (`forecast/scenarios.py`): a nested shift is refused with the flat fields in
  the lead's own numbers ("write shift_pct -25"); an absolute shift under 0.2% of the base level, and a `shift_pct` below 1 whose
  reason states the per cent it meant, are refused with the fix.
- GOLD `8df665f9` (open, not repaired): four scenarios carry prediction-market prices labelled judgement (US invades Iran 3.6%,
  Putin out 8.5%, ceasefire 66.5%). `market_probability_traced` did not match them because the contracts' windows differ from the
  scenarios': "invade Iran before 2027" settles three weeks after the data, and its price was used over a twelve-month horizon. The
  defect is a short-window price applied to a longer window, not the label. Owner decision (2026-12-09): scale by a constant
  hazard. Built (`prediction_quality.scale_market_windows`, applied to `scenario_forecast` arguments in `goal.py` from the stored
  history and the pack's own dates, so replay-stable): a scenario probability equal to a liquid "by/before a date" price whose
  contract ends inside the horizon becomes p_H = 1 - (1 - p)^(H/w), labelled market with both windows in its evidence;
  `market_probability_traced` accepts it when the stated price is in a market call for that address and the probability is the
  stated conversion (`_scaled_market_traced`). Guard added beyond the decision, for the owner to confirm: a window is stretched at
  most four times (`MAX_HAZARD_STRETCH`). On the stored GOLD call, "invade Iran" (3.6% over 23 days) would become 43.3% over 356
  days, a fifteen-fold extrapolation of a near-expiry long-shot price; it is left unscaled with a note that the market does not
  price the horizon. "Putin out" (8.5% over 204 days) becomes 14.4% over 356 days.
- EPL `6992a2ab` (`done_verified`, audit, not repaired yet): the "Drivers by dimension" table pads dimensions with rows that state
  they do not act on the target ("Xabi Alonso pressure ... Not a PL club ... no direct PL impact"; "Coaching background link ...
  amateur club"), files a Manchester City funding investigation under "Geopolitical", carries one malformed row (`| Management|
  Management |`, seven cells under a six-column header) and sizes no driver, while sourced sizes exist (Understat: season xGD fits
  final points at R-squared about 0.83; research note `research_notes/driver_magnitudes_2026-12-09.md`). Next: drop a driver row
  that says it has no effect on the target, and repair a row whose cell count differs from its header.
- Tests: `tests/prophet_agent/test_r072935_repairs.py` (fixture `fixtures/mission19/aurate_05825a67.history.json`, the stored
  driver_scan rows of that live run). Replayed on the five stored answers: the new score check fires on `aa7026ea` only; the driver
  claim check fires on `05825a67` only, and its fix passes the check.

## Round 20261209-093233 (on 2664800): 3 of 4, and the repairs after it

AURATE `6fb4aab3`, EPL `6992a2ab` and SPX `05ef2566` ended `done_verified`. GOLD `f0edf099` ended `partial_unverified`
(`not_settled`).

- **GOLD `f0edf099`:**
  - The World Bank monthly table has 89 columns. The lead read it by position in the sandbox and took Tin (latest 44,151), then
    Nickel (15,646), for gold, which the sheet prices at 3,821 for 2026M11. It found the gap against spot quotes near 3,800 but
    never closed it.
  - Repair: `world_bank_pink_sheet` takes `column` (a local parameter, never on the URL). `containers.select_column` returns
    the date (YYYY-MM) and that one column, matching the name without its unit: exact first, then as a prefix, then as a
    substring. More than one match, or none, is refused with the names to choose from.
  - The direct hint of `search_open_data` now carries the commodity's own column name (gold gives `{"column": "Gold"}`).
- **SPX `05ef2566`:**
  - The lead again sent shift -0.15 (index points) for "a 15% level shift", and the call ran: the same defect as round 072935.
    The scale check in the uncommitted repairs refuses it with "write shift_pct -15".
  - Start 0 was refused on all four scenarios. It now means the first forecast step.
  - The run's judgement held 0.75 of the probability, with the base case 13%. Under the new caps the lead would be refused,
    with 0.083 per judgement scenario as the fit.
- **AURATE `6fb4aab3`:** one `driver_map` benchmark with a malformed value refused the whole record. The partial-record repair
  from round 072935 keeps the valid items.

- **Finish evaluator, value and date (the RBA case in the 2026-12-09 handoff):**
  - The evaluator refused a finish for "4.35% on 2026-11-30". The series holds 4.83 on that date, and 4.35 only in July and
    August. `grounding.misdated_figures` checks each figure the refusal ties to a date against the delivered pack.
  - A refusal that rests on a misdated figure is answered with the correction and does not count toward the five-refusal limit.
    It is answered once per figure (`goal._misdated_rejection`).
- **Next-call hint:** the hint that carries the recorded scenario odds into a ready `scenario_forecast` call now fits the
  judgement probabilities to the caps first.

## Round 20261209-105307 (on 0857c57, the same code as 2664800): 3 of 4, and the repairs after it

AURATE, EPL and GOLD ended `done_verified`. GOLD verified on the old code, before the `column` repair, so that repair is not
measured yet. SPX `2ab20e21` ended `partial_unverified` (`blocked_by_check`, `unverified_figures`) after 117 minutes and 56
iterations.

- **SPX, the series:**
  - At step 1, `official_series` saved 1,872 months (Shiller to 2016, then FRED) as `{run_id, file}`. Its result says to use this
    series for the backtest and the forecast.
  - The state card that survives compaction listed only sandbox outputs. At step 788 the lead wrote "we don't have the run_id",
    downloaded FRED's 2,608 daily closes and forecast 121 months. The backtest got 4 origins instead of 12.
  - The finish was refused with `series_covers_download`, whose message named the FRED file as "a pasted preview". The message
    was wrong: the aggregation exemption missed the resample, because that call saved its monthly file and then failed on a
    second save.
  - Repairs:
    - The state card lists every series a tool saved (`goal._tool_saved_series`), with its span.
    - The check reads the official series' count from its span, which is all the planner's view carries. When the forecast
      used under half of an official series it names that source (`contracts._official_series_in_hand`).
    - A sandbox call that wrote outputs before failing counts as an aggregation.
- **SPX, `unverified_figures`:** "2027 EPS ~$270 (Reuters compilation, 4 Dec 2026)" appears in no tool result of the mission.
  The guard was right to hold it.
- **SPX, earlier refusals:** a draft gave concentration figures (top-10 weight 40.6%) that sub-agent a21 had reported as not
  established. The final answer marks them as a gap, as it should.
- **Driver depth, the baseline before the briefs:** `driver_transmission`, replayed offline from the ledger on this round's four
  missions, is met by none of them. They recorded 13, 6, 19 and 30 findings, and none of those findings carries a traced size
  or counter-evidence. The briefs and the check first ship in `54d77e7`, so the next round is the first measured one.

## Round 20261209-125015 (on d6085c2, the first with the judgement caps): 2 of 4, and the repairs after it

AURATE and EPL ended `done_verified`. GOLD `0f3b1d07` ended `partial_unverified` (`unverified_figures`). SPX `d14c0cbb` ended
`partial_unverified` (`blocked_by_check`, `unverified_figures`). The round took 116.9 minutes.

- **Judgement caps, live:** GOLD's lead was refused five times before one call ran (steps 691, 694, 703, 708, then 723): twice for the
  per-scenario and base-floor caps, twice for the 0.05-nat budget (the first ask was 0.129 nats; "Geopolitical escalation" alone is
  1.27 nats). The run that went through held the base case at 0.56 and later 0.72. The caps bind as designed.
- **Defect in the refusal path:** `redact` cut every tool error to 300 characters, in the ledger and in what the lead sees.
  The cap refusals end with "Send the same scenarios with these probabilities: ...", which sat past the cut, so the lead never saw
  the numbers that fit and retried with 0.1 each. Tool errors now keep 1,500 characters (`TOOL_ERROR_CHARS`), still scrubbed for
  keys, and the observation is still clipped at 4,000. SPX dropped its geopolitical scenario after two such refusals (steps 790,
  793), which left "scenarios applied 1 of 2" at the finish.
- **GOLD, `unverified_figures`:** the answer's "$37.7 bn" (ETF net inflow) was read as a different figure from the source's
  "$37.70bn", because a space before `bn` made it an unscaled 37.7. `grounding._NUM` now takes one space before `bn`.
- **Column parameter, live:** the lead called `download_open_data` with `{"column": "Gold"}` and got 803 months of date and gold
  price only, so the `column` repair works.
- **SPX, the scenario that fitted to 0.2%:** the harness relabelled the market-priced 2027 recession (26.5%, shift -25%) as
  judgement, and the budget then fitted it to 0.002. A held shift is measured at its full size wherever it applies, and the
  band is narrowest in the first months, so a shift with no `start` or `ramp` measures 23.7 nats. The budget refusal now says
  that a shift which builds over the horizon (`start`, `ramp`, `end`) costs less.
- **SPX, `fundamentals_covered` (industrial, `concentration_themes`):** four lane searches found no top-10 weight, in this round
  and in round 105307. slickcharts.com and spglobal.com answer automated reads with 403. State Street's SPY daily holdings workbook
  loads (200) and carries every constituent's weight, with the as-of date in its title rows (07-Dec-2026 when read). It is now
  the open-data source `spy_holdings` (licence key `ssga`, row in `DATASET_LICENCES.md`, marked not verified). The family's data hint
  and a `search_open_data` hint name it. The converter drops the title rows, so the answer cites the fetch date.
- **SPX, `unverified_figures` ("10,760"):** the final-step 90th percentile in the pack is 10,761.37 and the answer wrote 10,760,
  rounded to tens while its other figures (6,037 and 8,047) were to the unit. The check was right; the composer should copy
  the stored figure. No repair; watch for it.

## Round 20261209-144720 (on 4b6feec, 1,500-character tool errors and the spaced "bn"): 2 of 4, and the repairs after it

EPL `0bcfac00` and GOLD `f775d19e` ended `done_verified`. AURATE `e52e7688` ended `partial_unverified` (`blocked_by_check`) and SPX
`a6da1c1d` ended `partial_unverified` (`unverified_figures`). The round took 73.0 minutes. The GOLD repair (spaced "bn") held: GOLD
passed, and no cap refusal text was clipped.

- **AURATE, `answer_total_withheld` false positive:** the answer wrote "Judgement probabilities capped at 1.3% each (total 2.6%)".
  The pack withheld the horizon total of a level, and `claimed_totals` read "total 2.6%" as that total. A per cent total in a
  sentence about probabilities, scenarios or weights is a share of probability mass. `grounding.claimed_totals` now drops it (a real
  total in a scenario sentence is still caught).
- **SPX, root cause of "three judgement scenarios capped and not applied":** the lead saved `series_log.json` and forecast the log
  of the index. The answer led with "9.006" (log points; the index is about 7,350). `shift_pct` is per cent of the base median, so
  a -8% shift read as -0.7 log points, "AI/tech earnings disappointment" measured 340 nats from the base (budget 0.05) and all three
  judgement scenarios were dropped after two refusals (steps 891, 894). The recession scenario that was held (-15%) was also -1.3
  log points, a factor of four, not the intended 15 per cent. The caps did their job on a wrong-scale input.
  Repairs: a blocking contract check `forecast_in_level_units` (an equity index or gold whose forecast history ends below 30 is a
  log; the message names the level it implies and says to rebuild from the level series), and a sentence in the `backtest_series`
  description that a price goes in its own units because the tools build the band in logs.
- **SPX, `unverified_figures` ("37.2"):** the figure is not in the composed answer text I could search (searched "37", "37.2"); it
  came from the report document or an outside claim. Not diagnosed; recheck on the next SPX record.
- **SPX, fundamentals:** fiscal policy and the geopolitical risk index were not researched after more than 900 steps, mostly
  web_research and web_fetch. The finish said so, so the status is honest. Watch whether the SPY holdings source (79cfa36) and the
  level-scale check let the lead finish the scenarios in fewer steps.
- **Not measured:** the round that started on 79cfa36 at 16:00:27 is the first with SPY holdings and the ramp hint; this round's
  repairs are in the round after it.

## Round 20261209-160027 (on 79cfa36): 4 of 4

All four missions ended `done_verified` (AURATE 97.5, EPL 94.6, GOLD 74.9, SPX 107.3 minutes; 107.3 for the round). First 4 of 4 since
the judgement caps. Audit of the stored answers:

- SPX used `download_open_data source spy_holdings` (the concentration source from 79cfa36), forecast the level series (8,047 by
  December 2028, range 6,037 to 10,762, in index points, not logs), ran 7 `driver_map` calls and one `scenario_forecast`.
- AURATE and EPL ran 6 and 9 `driver_map` calls. The AURATE answer states probabilities capped with a per cent total again; this round
  passed, but the check repair in defe14a covers that wording.
- Not audited this round: the share of missions meeting `driver_transmission`, and how many cap refusals each lead took. Both stay open.
- Ship gate: this round ran on 79cfa36, which does not contain defe14a (level-scale block, probability total). The three consecutive
  4 of 4 rounds must run on a sha with every repair, so the count starts at the round on defe14a. It is 0 of 3 for that sha.

## Mission 20 (started): transmission depth of the drivers

Measured live on `2664800`, the first rounds with `composer.v13` (Mission 19 left this unmeasured): of 113 findings recorded with
`driver_map` across eight missions, 6 carried a magnitude, 6 a trigger, none a lag and none counter-evidence. With the strict
measure below, the five stored answers have one sized family between them (EPL `regulation_finance`) and none with counter-evidence.
The prompt alone does not produce depth.

- Standard: per domain, families whose push on the target is sized (the `magnitude` field: a figure with its unit or basis, and a
  lag or timing) with a figure of that size printed by the call holding the finding's evidence (a size from memory does not count),
  and families with counter-evidence (`counter`). Minimum 3 sized and 2 countered (a league 2 and 1)
  (`driver_families.TRANSMISSION_MINIMUM`).
- Enforced: `driver_quality.check_transmission` (`driver_transmission`), severity warn for one live round (measured first, as
  `scenario_depth` was), then block if the lanes can meet it. `driver_map record` lists the missing depth in `coverage.missing`, so
  the lead sees it at record time. Lane and dimension briefs ask for magnitude, lag, counter and trigger read from a cited source.
  The answer gains a code-written table of the sized and countered findings, every cell a stored field of a traced record.
- Not done: a size is traced as a number on the cited page, not as the same claim; elasticities are not estimated by the system
  (the driver scan scores covariates, it does not report a coefficient); counter-evidence is prose and is not checked.

### Judgement weight (owner decision 2026-12-09, after deep research)

In round 20261209-072935, SPX `4f531250` had judgement holding 0.50, a market 0.30 and the recession model 0.117, leaving the
base case 8%. GOLD `f0edf099` had judgement at 0.75 after the harness relabelled a market. The report `reports/Judgement scenario
weighting methods.md` (git-ignored, local) found no central bank that publishes a numeric cap on judgement weight, and none that
lets judgement hold most of the probability. It also found that a cap on the total share does not measure how far the
probability moves the forecast. The owner chose the report's full design:

- **Share:** the base case keeps at least 0.50. Judgement is capped at 0.25 in total and 0.10 per scenario. Market and model
  probabilities count only toward the base floor (`scenarios.within_caps`, `fitted_probabilities`).
- **Distance:** the judgement scenarios' weighted Gaussian divergence from the base is capped at 0.05 nats
  (`scenarios.divergence`, `within_budget`). By convexity this bounds the mixture's own divergence. A held shift counts as added
  spread, because its mean is not applied. An applied shift counts as a mean move.
- **Enforcement:** a lead call over a cap is refused, and the refusal lists the probabilities that fit. A call the harness writes
  has its judgement probabilities lowered and stored as applied (`fundamentals_tool.fit_scenario_args`, `_fit`).
  - Example: a market relabelled as judgement by `market_source_fix` or `model_probability_fix`.
- **Stage zero:** each result carries `judgement_weight`, marked as a prior and not a finding. It includes the totals, the
  divergence, any capped scenarios, how far the tails moved, and a flag when every judgement shift points the same way. The
  adjustment ledger stores the same measure, so a scored record can later earn judgement weight through the credibility blend
  Z = n/(n+K), K = 20.
- **Status of the numbers:** they are design choices, not sourced facts.
- **Short-window market prices:** prices whose contract window is shorter than the horizon are scaled at a constant hazard. The
  4x stretch guard was confirmed by the owner.

## Open

- Measure the next panel rounds: lane met share, partial reasons, dimension coverage in answers.
- Workspace use in live runs (Mission 17, 3d): still zero rows.
- EPL round time (69.6 minutes with 21 lanes).
- Measure whether the judgement caps and divergence budget are refused calls that the lead then fails to repair (one retry expected).
- web_research lanes that re-send the same family with reordered queries (AURATE a4, 16 calls): every call returned unrelated
  pages for `site:abs.gov.au` queries. The research digest now carries `site_misses`: each site asked for that gave no source,
  with the advice to read an address on it with web_fetch (`_site_misses`). No primary-page registry exists for Australian
  activity indicators (GDP, retail trade, PMI), so round 0 reads nothing; each page would need its URL measured first.

## Round 20261209-174751 on defe14a: 2 of 4

AURATE and EPL done and verified. GOLD and SPX partial. Ship-gate count: 0 of 3.

- GOLD 58e0f576, `series_covers_download`: a false refusal from two defects in `_series_read_from_download`.
  - The planner cut the World Bank file (803 months) to the 323 months from 2000 in code, which is a regime choice; gold was
    fixed before 1971.
  - The check missed the chain twice. Sandbox outputs are `{path, bytes, sha256}` records whose text was taken as a file
    name. The cell that wrote `gold_raw.json` failed after saving it, so it counted as not run.
  - Both are repaired, and so is the same record-reading defect in `goal._grain_source`. Replayed, the check passes.
- GOLD, unverified figures: the driver table gave each FRED driver's current level (real yield 2.18%, dollar index 119.6,
  breakeven 2.32%, Brent $72.4, M2 $21.4T). `driver_scan` printed only the date of each driver's last point, so these levels
  came from nowhere, and grounding was right to flag them. `driver_scan` now prints `last_value`.
- SPX 0a04c609, the fundamentals check failed for `concentration_themes` and `fiscal_policy`.
  - All five dimension researchers spent their 20 steps on searches and fetches, and none called `driver_map`.
  - The industrial researcher reported "Findings recorded via driver_map" with a run id that does not exist.
  - Each retry was told not to search again, and fetched eight more pages.
  - The lead then called `finish` ten times.
  - Repairs:
    - A researcher that has recorded nothing is offered only the recording tools once five or fewer steps are left, or as
      soon as its finish is refused (`goal._record_focus`).
    - A retry researcher gets no search or fetch tool.

Round 20261209-192833 is running on 11665e9. It carries B1 and D but not these repairs.

## Round 20261209-192833 on 11665e9: 1 of 4

EPL done and verified. AURATE, GOLD and SPX partial. Ship-gate count: 0 of 3. The round ran on 11665e9, which has the
centre shift and the failure cache but none of the later repairs.

- SPX 99b5f3c6 and GOLD 54df15a2, `answer_total_withheld`: both answers carried the scenario-cap line ("total <=25%", "10% total").
  The pattern that keeps a per cent probability total from being read as a summed level matched only "total of N%". It now
  matches a bound and the figure written before the word. Both stored answers pass.
- AURATE ba6871d8, `driver_transmission` (a block since the audit): `commodities_energy` and `sentiment` sizes were not in the
  text of the evidence given ("sub-agent a16 report, source S115"). The lead re-recorded twice and the run ran out at 91
  minutes, after also re-pricing a market-labelled scenario once. The refusal now names each family, the numbers looked for
  and the evidence given. This one is a real gap, not a false positive. The unverified 52.1 was a GPR reading that
  `risk_regime` marked as not measured, so grounding was right.
- The loop's dimension researchers run side by side from e7fbb33, so this round did not measure that change.

## Round 20261209-212919 on e7fbb33: 2 of 4

EPL and SPX done and verified. AURATE and GOLD partial. Ship-gate count: 0 of 3.

- AURATE b994aeeb, `answer_band_matches_pack`: the answer gave the first-step range (4.60% to 5.08%) and then the same range
  at the five-year horizon. The pack ends at 1.75 to 7.57. The mechanical fix rewrote the first range it found, which was
  the first step, so the five-year figure was never corrected. The fix now skips a pair whose own clause names the first
  step. Replayed on the stored answer: the check goes from failing to passing, and the first-step range is kept.
- GOLD 8fdcfdf5, `market_probability_traced`: a scenario labelled "market" at 0.3 cited Kalshi's January 2027 "Above 4.25%"
  contract, which is a different event and horizon from "rate below 4.0% by mid-2027". The strict label check refused it as
  designed. No code change; the scenario should be priced as judgement.
- Parallel dimension researchers ran in every mission of this round (three at once), so D5 is measured: the first backtest
  came 22 to 33 minutes in (AURATE 22, SPX 33, GOLD 26; EPL had none), against 52 to 82 minutes in round 212919's
  predecessors (fca6c8c3, 58e0f576, 0a04c609). The measure is from the first ledger write to the first completed backtest.

## Rounds 20261210-060233, 071225 and 081520 on f10d49d: 3, 3 and 1 of 4

AURATE verified in all three, which the band fix (f10d49d) was written for. SPX partial in all three, EPL and GOLD partial in the
third. Ship-gate count: 0 of 3. Only the third round's missions were still in the database; the first two SPX failures
(`unverified_figures`, then `blocked_by_check`) cannot be replayed and are not diagnosed here.

- GOLD 5f8ce717, `market_probability_traced`: "Fed funds rate at or below 4.25% after 27 Jan 2027 meeting" at 0.315 cited Kalshi's
  "Above 4.25%: 68.5%" for that meeting. 1 - 0.685 is 0.315, so the price was stored and the scenario its complement. Two defects
  hid it. The probability was compared with the YES price only. And a contract question written "Jan 27, 2027" read as the bare
  year 2027 (a day between the month and the year was not parsed), so the title's month scope and the question's year scope
  disagreed and every matching price for a meeting written that way would have been refused. A scenario that is the "at or below
  X" side of an "Above X" row, with the same X and one minus the YES price, is now traced; a different level or price is still
  refused. Replayed: false on the committed code, true now.
- SPX 6bf65e64, `market_probability_traced`: "Fed holds rates higher for longer" at 0.15 cited the same contract; 0.15 is neither
  68.5% nor 31.5%. The refusal stands and names the stored prices.
- SPX 6bf65e64, unverified '155': "trending upward over 155 years" for a series from 1871-01 to 2026-11. A length in years from
  a stored first and last date is now in the grounding pool (the whole years, the rounded years and the years to one place).
- EPL 36f3fb69, `answer_team_probability`: "SCR compliance assumes all title contenders remain under 70% UEFA limit" sat on a line
  that named Manchester City, and 70% was read as its title chance. A percentage that is the figure of a limit, cap, threshold or
  ratio is a rule's number and is skipped. Replayed: fails on the committed code, passes now.
- Not changed: a month-first date with a day ("Dec 31, 2026") now has the month scope that the day-first form ("31 Dec 2026")
  already had, so the two orders agree; neither matches a bare-year contract.

## Round 20261210-085241 on f10d49d: 3 of 4

AURATE, EPL and GOLD verified. SPX 586122d2 partial; the fourth SPX partial in four rounds on this sha. The next round (09:33) serves
617c750, which has the three false-positive repairs above but not the change below.

- SPX 586122d2: dimension research did not close. `download_open_data` was refused five times with "this mission already holds 10
  files". The ten files are the request's limit and are shared by the lead and every researcher. One delegated researcher had
  downloaded five Geopolitical Risk CSVs (monthly, daily, event type, country), others FRED fiscal series and SPY holdings
  tables, so the lead's own download, the concentration family's and later ones were refused, and the volatility family
  ended with one dated finding. Since D5 the dimension researchers run three at once, so they now race for the same ten files.
  The dimension brief now tells each researcher to download at most two files and to read tables with `web_fetch` or
  `find_in_page`. Not measured yet: it takes a round.
- SPX unverified '1.12%' is not in the stored answer text and could not be traced; not repaired.

## Round 20261210-093309 on 617c750: 3 of 4

EPL, GOLD and SPX done and verified, the first time SPX passed in five rounds (the three false-positive repairs and the file budget
were not in that round's sha except the first; the file budget came after). AURATE 07e87af8 partial, `stalled`. Ship-gate count:
still 0 of 3.

- AURATE 07e87af8: the lead re-recorded `driver_map` about twenty times between steps 241 and 294 and the stall guard ended the run at
  70 minutes. Its own evaluation had said "met" at step 230; the later stall evaluation blamed findings that cite "driver_scan step
  26". That is not the blocker: the stored scan scored inflation and labour_market, and scanned families count as researched
  without a record. What did block the finish is not recoverable from the stored events (the lead's later record calls left no
  ledger rows and the messages are empty), so the root cause of the stall is not found. Recorded as open.
- Found in the same mission: a delegated researcher fetched one Internet Archive copy of the ASX rate tracker eight times, each time
  the same 2,015 characters of introduction. A page that has returned the same text three times in a row is no longer fetched again
  in the mission (`SAME_PAGE_FETCHES`); a page that changes between fetches still is.

## Round 20261210-103719 on 77f537c: 1 of 4

AURATE verified. EPL, GOLD and SPX partial, each `blocked_by_check`. Ship-gate count: 0 of 3. The round carried the repairs of 617c750
and the file budget of 77f537c, not the same-page guard of fbc635e.

- EPL 5147b305, `answer_team_probability`: false positive again. "squad costs capped at 85% of revenue (70% for Champions League clubs)"
  was read as 85% for Man City. The limit rule missed "capped" and the parenthetical figure. A rule cue (capped, limit, squad costs,
  SCR, PSR) in the clause before a figure, with no probability word there, now makes it the rule's number. Behind it sat a second
  false positive, "1.83 average margin, 30% draws" in a driver-map row read as 30% for Chelsea; a percentage that is a share of
  matches (draws, possession) is skipped. The stored answer fails on the committed code and passes now.
- GOLD 6f2f33e5 and SPX 00190c39, `market_probability_traced`: not false positives. GOLD labelled "Fed easing cycle accelerates"
  'market' at 0.0695 citing Kalshi "Above 4.25%: 69.5%" (a different event, and 0.0695 is that price divided by ten). SPX labelled
  "Fed pivot to rate cuts in H1 2027" 'market' at 0.35 citing the same contract (the complement is 0.315). The checks were right.
  The leads did not recover: GOLD's last evaluation said the label was "changed to judgement" though no scenario_forecast call
  followed, and SPX's relabel to judgement at 0.35 was refused for the 0.10 cap and it finished anyway. SPX also reached the
  `max_seconds` checkpoint and had a short second part. The cap refusal already names the compliant probabilities; the lead did not
  use them. Not changed: the owner rule is that an unmatched label is refused, not relabelled.
- Open: the lead's evaluator accepts a claimed fix that no tool call made. A check that the newest scenario_forecast call is the
  successful one the evaluation relies on is the candidate.

## Round 20261210-112931 on fbc635e: 1 of 4

AURATE verified. EPL `not_settled`, GOLD `not_settled`, SPX `blocked_by_check`. Ship-gate count: 0 of 3. This round had the
same-page guard (fbc635e) and not the EPL repair of 12bcd4f. Reports from this session did not consult AXION SharePoint.

- GOLD 767aa4e2: the scenario call labelled "Fed pauses/cuts" (0.15) and "Fed hikes more than priced" (0.2) 'market', citing a
  Kalshi Jan 2027 FOMC contract "Above 4.25%: 69.5%", a different event. The evaluator said so five times in words ("relabel it
  judgement at 0.10, or fetch the contract"). The planner answered `finish` with the same rationale six times in a row and
  sent no scenario_forecast after step 110; the mission ended at the rejected-finish limit. Iterations 24 to 34 were this loop.
- SPX affbc20d: the same label ("Fed policy tighter than priced", 0.15) from the same contract. The lead sent a call that the
  caps refused (step 134), then finished. The refusals were right; the lead did not send a call that fits.
- EPL b156eac4: the management driver family had no traced research. The researchers' searches for injury and manager news
  returned unrelated pages ("university bomb hoax", transfer talk); a21 made eight searches and no fetch. Not a check fault and
  not repaired: the search tool's relevance for club news is the cause. Open.
- Owner decision 2026-12-10 (asked): keep refusing, and put the ready-to-send corrected call in the refusal. The harness still
  does not relabel (decision of 2026-12-09 holds). `prediction_quality.market_fix_hint` builds the call (the unmatched
  'market' scenarios as judgement, probabilities fitted to the caps, via `market_source_fix(force=True)`); `goal._market_hint`
  appends it to the contract refusal and to the evaluator's not-met note. Replayed on both stored missions: it yields a call
  with the pack, the scenarios and the fitted probabilities (GOLD 0.049, 0.049, 0.017 judgement plus the 0.114 model scenario).
  Whether the lead sends it is measured in the next rounds.

## Round 20261210-125521 on 12bcd4f: 3 of 4

AURATE, EPL and SPX verified. GOLD 1e5af1f4 partial (`market_probability_traced`, three unverified figures: 4.35%, 107.2, 150).
Ship-gate count: 0 of 3 (the round lacked the b05175b fixed-call hint). EPL verified live with the 12bcd4f team-probability
repair: the first EPL answer to pass since the rule-percentage false positives.

- GOLD: "Fed cuts earlier than priced" 0.3 labelled 'market', citing "69% probability Fed funds rate stays above 4.25% at Jan 27".
  The complement of that contract is 0.31, but the scenario is "earlier than priced", not "at or below 4.25%", so no stored
  price matches; the refusal is right. This is the same mislabel as the two earlier rounds, from the same Kalshi contract. The
  next round, on b05175b, is the first with the corrected call in the refusal.
- Open: the unverified figures 4.35%, 107.2 and 150 were not traced in this round.

## Round 20261210-134749 on b05175b: 2 of 4

EPL and SPX verified. AURATE db274956 `not_settled`, GOLD 7146650a `blocked_by_check`. Ship-gate count: 0 of 3. Reports from this
session did not consult AXION SharePoint.

- GOLD: the same Fed mislabel a fourth time ("Fed cuts sooner than priced" 0.15 'market' from Kalshi "Above 4.25%"), now with
  the corrected call in the refusal (b05175b). The lead finished three more times and sent no scenario_forecast; the first
  scenario call came at iteration 23 after a max_seconds checkpoint, so the part ended on the contract.
- AURATE: the planner answered finish with an identical rationale five times after the evaluator refused it (the last
  observation stated 4.83% where the event calendar records 4.85%; geopolitics and sentiment pushes untraced).
- Cause shared by both: after a refused finish the lead planner answers finish again, whatever the refusal says or carries
  (also GOLD 767aa4e2 six times). Words and the ready call did not change it.
- Repair: the plan that follows a refusal is asked without finish on offer (`goal._finish_refused_now`, `_without_finish`),
  one plan per refusal and at most two refusals; the plan after that call may finish. The harness sends no call and relabels
  nothing; the lead still composes the call. A sub-agent is unchanged. Measured in the next rounds.

## Round 20261210-141958 on 8640089: 2 of 4

AURATE and SPX verified. EPL bae7aab4 `blocked_by_check`, GOLD 252a58b5 `not_settled`. Ship-gate count: 0 of 3. The round ran
on 8640089, before the no-finish plan of 6f9f5f5. Reports from this session did not consult AXION SharePoint.

- EPL: `answer_scores_match` read "r² 0.62 at 10 matches predicting final 28" in a driver-map row as an RPS score (the stored
  RPS scores were 0.216 to 0.231). A decimal introduced as an r-squared or a correlation is that statistic and is skipped;
  "scores 0.62 on RPS" still fails. This is the third check in a row (limit percentages, draw shares, r-squared) that read a
  driver-table number as the quantity the check guards; a check that reads table rows of the driver map by their column is the
  candidate.
- GOLD: the lead answered finish at least five times in a row after refusals naming the scan findings without ledger decisions
  (the call at step 35 errored and no later call succeeded) and an unmatched 'market' scenario ("Fed cuts accelerate").
  The refusal even carried the cell to run. Same planner loop as the two rounds before; 6f9f5f5 is the repair, unmeasured.

## Round 20261210-151735 on 6f9f5f5: 4 of 4

AURATE, EPL, GOLD and SPX all `done_verified` (40 minutes). Ship-gate count: 0 of 3 under the strict rule (loop 3 counts rounds on
a sha at or after a8db428, which adds the r-squared repair; 6f9f5f5 lacks it). Reports from this session did not consult AXION
SharePoint.

- The round had no refused finish in any lead evaluation (no `not_met` between a plan and the next), so the no-finish plan of
  6f9f5f5 was not exercised. The 4 of 4 shows the earlier repairs hold on a clean run; it is not evidence that the planner loop is
  fixed. The loop is measured only by a round that has a refusal.
- Next: rounds on a8db428 (r-squared repair included). Two more 4 of 4 after one on that sha are needed.

## Round 20261210-155746 on a8db428: 3 of 4

AURATE, EPL and SPX verified. GOLD e873d2db `blocked_by_check` (`answer_total_withheld`). First round on a sha with every repair
(a8db428): the strict ship-gate count stays 0 of 3. Reports from this session did not consult AXION SharePoint.

- GOLD: "Judgement probabilities ... capped at 6.8% each (total judgement budget 25%)" was read as a total of the price level
  over the horizon. `_PCT_TOTAL` skipped "total 2.6%" and "total <=25%" but not a word between "total" and the figure. It now
  skips "total judgement|probability|scenario|prior budget|cap|mass|weights N%". A real total claim still counts.
- The lead's scenario_forecast calls in this mission: five failed or rejected calls (unknown argument 'mix', a pack id that was not
  a run id, probabilities summing to 1.31, the caps) before one passed at step 221, with finish and a met verdict between.
  The no-finish plan (6f9f5f5) was on this sha; the planner sent scenario_forecast after every evaluator verdict here. The loop
  of the earlier rounds did not recur, which is consistent with the repair but is one mission, not a measurement.
- Fourth check in a row where a probability-budget number was read as a quantity (limit percentages, draw shares, r-squared,
  this). The wording about caps lives in the answer's own scenario paragraphs; a check that masks the scenario section of the
  answer before the total and score checks read it is the candidate.

## Round 20261210-164248 on f058e89: 4 of 4

AURATE, EPL, GOLD and SPX all `done_verified` (46 minutes). The sha contains a8db428 but not 483bc0b (the judgement-budget total
skip made after round 155746), so under the strict rule (a sha with every repair made so far) it does not count: ship-gate count
0 of 3. The round on 483bc0b is the first that counts. Reports from this session did not consult AXION SharePoint.

## Round 20261210-172853 on 483bc0b: 3 of 4

AURATE, EPL and GOLD verified. SPX 51cd3078 `partial_unverified` (`stalled`, 25 minutes). First round on a sha with every repair
made so far; ship-gate count 0 of 3. Reports from this session did not consult AXION SharePoint.

- SPX: `official_series` saved `out/series_official.json` (run 39d4bf91). The lead carried it as `out/series_official.json` and
  opened `in/carried/out/series_official.json` in ten cells (steps 85 to 122). The sandbox mounts a carried file at
  `in/carried/<file name>`; each cell printed a listing with `in/carried/series_official.json` and the next cell kept the old
  path, so the stall rule stopped the mission with the series sourced, scanned and never forecast.
- Repair: a carried file is also mounted at the path its carry item names, `in/carried/out/<file name>`, so the cell runs as
  written. A second file of the same name keeps only its run-prefixed name, so the carry path never switches to another run's file.
  The runner accepts `carried/out/<name>` and nothing deeper.

## Round 20261210-181102 on 0059fa0: 4 of 4

AURATE, EPL, GOLD and SPX all `done_verified` (96 minutes). The sha predates the carry-path repair (1860ed5), so it does not
count: ship-gate count 0 of 3. The round on 93d558e (every repair so far, including the one below) is the next that counts.
Reports from this session did not consult AXION SharePoint.

- AURATE f3f4ae03 was verified, but only after 96 minutes, 21 lead plans and 19 sub-agents. The fundamentals check refused the
  lead's finish four times for driver families with no traced research (commodities and energy, monetary and fiscal policy,
  market pricing, geopolitical). Each time the lead sent five researcher lanes. Together they fetched 167 pages and recorded 4
  driver_map findings.
- Cause: the researcher agent type has no driver_map. A lane could record only when the lead's brief happened to list it
  (a3, a4 and a7 did, and those are the three lanes that recorded). The research the check asked for was done and then thrown
  away, so the check could not be met by the lanes it kept sending.
- Repair (93d558e): a researcher lane in a mission with driver_map gets driver_map among its tools, and its lane brief ends
  with a line to record each driver found, with family, signal, channel and evidence. The task stays the lead's own words,
  as the activity panel shows it and the repeat-brief check compares it. Successor lanes get the same.

## Round 20261210-194700 on 93d558e: 2 of 4

AURATE and EPL verified. GOLD 65f61dbd and SPX c90e03c1 `partial_unverified` (`blocked_by_check`). First round on a sha with
every repair made so far; ship-gate count 0 of 3. Reports from this session did not consult AXION SharePoint.

- AURATE: verified in 33 minutes, against 96 in the round before. That round needed 19 sub-agents to get past the fundamentals
  check; here the researcher lanes could record their findings (93d558e). One mission, consistent with the repair, not a measurement.
- SPX: "Judgement probabilities are priors, not measured frequencies; they are capped (base >=50%, judgement <=25% total,
  <=10% each)" was read as a total of the index level (`answer_total_withheld`). The cap skip needs a probability word, and the
  semicolon cut "Judgement probabilities" off the half with "25% total". Sixth round in which a probability-budget figure was
  read as a quantity. Repair: what a per cent is a share of is read from the whole line or bullet; the total itself is still
  read per sentence. The stored SPX answer passes the check with the repair.
- GOLD: two checks.
  - `answer_shift_dates_match` was right. The answer reported "a changepoint in 2019" and the saved scan has no 2019 break;
    the lead fixed the level-shift list and kept that clause. Not changed.
  - The fundamentals gap: the lead's three scenario_forecast calls came at the end of the second time budget and all failed.
    The first had an unknown argument (`method`). The second passed `pack` as the carry object forecast_report returned,
    `{"file": "out/forecast.json", "run_id": ...}`. The third gave every scenario `impact_pct: {low, high}`. One report call
    later the budget ran out.
  - Repairs: scenario_forecast reads the run_id of that carry object, since it names the pack exactly. A scenario with no
    shift now gets an error that names the field it gave and did not read (`impact_pct`), and says how to give a range as one
    shift_pct.

## Round 20261210-204545 on 801ca67: 4 of 4

AURATE (33 minutes), EPL (22), GOLD (93) and SPX (52) all `done_verified`. The sha predates 70b8fef (the probability-cap and
scenario_forecast repairs from round 194700), so it does not count: ship-gate count 0 of 3. The round on 70b8fef is the next
that counts. Reports from this session did not consult AXION SharePoint.

- GOLD was verified but used four time budgets (three automatic continues) and 1,112 steps: 102 web_fetch and 41 web_research
  calls, five sub-agents of which two stopped on repeats (21 pivots, 5 research calls with no source). scenario_forecast passed
  at its third call, after an unknown argument (`weights`) and the base-case floor. Time went to research, not to a check.
  Not changed; watch whether GOLD's run time stays near the four-budget ceiling.
- AURATE verified in 33 minutes again (32.6 here, 33.3 in round 194700), against 96 before the lane recording repair.

## Round 20261210-221837 on 70b8fef: 2 of 4

EPL and SPX verified. AURATE e972c3ea and GOLD dd9c7d04 `partial_unverified` (`unverified_figures`). First round on a sha with
every repair made so far; ship-gate count 0 of 3. Reports from this session did not consult AXION SharePoint.

- GOLD: the unverified figures were 4,431, 3,821 and 3,430, the same three as in round 194700. They are the drift, naive and
  TimesFM rows of the answer's "| Member | End value (USD/oz) | Basis |" table, and each is the last value of that member's
  stored path (4431.0104, 3821.0, 3430.1477). The row check reads a member's path only under a header about a path ("step",
  "month", "round"); "End value" is not one, so the rows were judged against the members' backtest scores. market_forward's
  3,988 passed only because the same figure is among its other fields. Repair: a header naming an end, final or last value is
  about the path too. The stored GOLD answer passes the figure check with the repair.
- GOLD also had a correct refusal, unchanged: two scenario probabilities were labelled as market prices from Kalshi contracts
  that do not match the events named (a fed funds level above 4.25% on 27 January 2027 used for a rate cut; "recession this
  year" used for early 2027). Owner decision 2026-12-10: refused, not relabelled.
- AURATE: correct refusal, unchanged. The answer gave "the RBA Index of Commodity Prices ... 124.5 (Nov 2026, SDR basis)". The
  only printed 124.5... is 124.589, the last value of the US dollar broad trade-weighted index (DTWEXBGS) in driver_scan, which
  is not the RBA index and rounds to 124.6. The lead finished three more times with the figure, and the run ended at the
  rejected-finish limit, partial as designed; the refusal also named a "40%" quote that is not a cash rate figure.

## Round 20261210-234611 on 8803ced: 3 of 4

EPL, GOLD and SPX verified (GOLD in 46 minutes, against 87 to 93 in the two rounds before). AURATE 3179e29d
`partial_unverified` (`blocked_by_check`, `unverified_figures`). The sha predates the GOLD end-value repair (5c5fc38), so the
round does not count; ship-gate count 0 of 3. Reports from this session did not consult AXION SharePoint.

- AURATE, correct refusal, unchanged: the answer's drivers table gave "ANZ–Roy Morgan index 84.5 (Nov 2026)". No call printed
  84.5; the tools printed 67.0 (week to 9 December) and 66.7 (week to 23 November), and the lead's own driver_map record said
  67.0. The figure was written at composition.
- AURATE, correct block with a misleading message: driver_transmission found 2 of 3 families sized (geopolitics, sentiment). The
  third record, commodities_energy, gave the magnitude "Not quantified in source", and the check read it back as "no figure is
  not in the text of 'https://www.rba.gov.au/publications/smp/2026/nov/'". The lead made no further driver_map call in its
  three remaining evaluation rounds. Repair: a magnitude with no figure is named as unsized, quoting what was written, and the
  message says to size it from a page that prints one or to size another family.

## Round 20261211-015003 on 3005ff3: 2 of 4

EPL (84 minutes) and SPX (64) verified. AURATE ed5fd14c (`blocked_by_check`) and GOLD bc5c562a (`blocked_by_check`,
`unverified_figures`) `partial_unverified`. First round on a sha with every repair before it; ship-gate count 0 of 3. Reports
from this session did not consult AXION SharePoint.

- AURATE, false refusal, repaired in 2d595c1: release_figures_match_calendar refused "436 monthly observations of the RBA cash
  rate target (FIRMMCRT) from August 1990 to November 2026, latest 4.83% on 2026-11-30 [`out/series.json > series > value`]"
  against the 4.85% decision of 3 November. 4.83 is the series' last monthly value (sandbox and inspect_data printed it; two
  days at 4.60 and 28 at 4.85 average 4.83), and the answer said on its own line that the series and the calendar differ,
  which is what the check asks for. The check now skips a line whose figure is traced to a file the run read and a difference
  another line explains with both figures; the fixer no longer writes the calendar's figure into such a line. The stored
  answer passes.
- GOLD, correct refusals: "672 monthly points from January 1971 to November 2026" (no call printed 672; the span is 671
  months), and "Fed pivot / rate cuts" at 0.255 labelled market, which is one minus Kalshi's 'Above 4.25%: 74.5%' after the
  January 2027 meeting. The check accepts that complement only for a scenario named as its side of the contract; this is the
  third round GOLD re-finished with the same label. Repair in b09380a: the message names the event the complement prices and
  a name that passes; renamed so in the stored history, the check passes.

## Round 20261211-031418 on 62bafae: 4 of 4

AURATE (92 minutes), EPL (46), GOLD (53) and SPX (71) all `done_verified` with no reasons. The sha contains every repair to
date, including 2d595c1 (AURATE calendar refusal) and b09380a (GOLD complement hint), so the round counts: ship-gate count
1 of 3. The next round runs on 7eb4be6, which adds only console changes (checkpoint notes, rich copy) and keeps every
repair. Reports from this session did not consult AXION SharePoint.

## Round 20261211-044637 on 7eb4be6: 4 of 4

AURATE (30 minutes), EPL (55), GOLD (48) and SPX (47) all `done_verified` with no reasons. Second consecutive 4 of 4 on a sha
with every repair: ship-gate count 2 of 3. The next round runs on afabd70 (a log-only commit on top). Reports from this
session did not consult AXION SharePoint.

## Round 20261211-054157 on afabd70: 3 of 4

AURATE (41 minutes), EPL (31) and GOLD (40) verified. SPX ec71401d `partial_unverified` (`blocked_by_check`,
`unverified_figures`). The run of 4 of 4 rounds ends at two: ship-gate count back to 0 of 3. Reports from this session did
not consult AXION SharePoint.

- SPX, false refusal: answer_scores_match read "11.4% probability (model, NFCI reading -0.422, Brier skill +0.109)" as giving
  0.422 as a Brier score, because "Brier" came later in the sentence. The stored Brier skill 0.109 matched. A score figure
  now has to follow its score's name, or be named after it within the same clause; the EPL misquote this check was built
  for (round 20261209-072935) and a misquote named after its figure are still caught. The stored answer passes.
- SPX, correct refusal and its cause: the driver table gave the August 2027 VIX future at 22.15, which no call printed. The
  page's VIX futures table is one paragraph (no blank lines), and the passage window was cut at a space after
  "| August 2027 |", so the agent never saw the price and wrote one. Windows over an oversized paragraph now end at a line
  break when one is in their second half, and overlaps start at a line's start, so a table row keeps its value.

## Round 20261211-062238 on 0d5c1b4: 2 of 4

AURATE (35 minutes) and SPX (34) verified. EPL effca471 `partial_unverified` (`not_settled`) and GOLD bdb21dbe
`partial_unverified` (`blocked_by_check`, `unverified_figures`). The sha predates the SPX repairs in 1c8df78; ship-gate count
0 of 3. Reports from this session did not consult AXION SharePoint.

- EPL, false refusal: a season simulation stores no health verdict, so the finish was judged on its 400-character rationale,
  which the schema cut at "xG weight was set to 1 but the 2025/26 results file contains ". Five evaluations refused it for not
  saying xG was unused (one said it was "cut off mid-sentence"); the planner sent the same finish each time and the run left
  not settled. The written answer said "**xG was not used** ... 0 xG pairs". A stored season simulation is now written before
  it is judged, as a stored forecast pack already was; the rationale is only the writer's draft.
- GOLD, false refusal: answer_total_withheld read "capped judgements (max 0.10 each, 0.25 total)" as the price's total. The
  probability-cap reading covered "25% total" but not a decimal share; a decimal below 1 in a line about probability is read
  the same way now. The stored answer passes; a real total is still caught.
- GOLD, correct refusal: "WGC Q3 2026: 2024 H1 record 483 t" was credited to sub-agent a6, whose report gives 321.2 t in Q3
  2026 and 675 t for January to September; no call printed 483. The lead wrote it from memory.

## Round 20261211-065938 on 1c8df78: 3 of 4

AURATE (42 minutes), EPL (41) and GOLD (44) verified. SPX 92cbcfcb `partial_unverified` (`stalled`, 80 minutes). The sha has
the SPX repairs but not the EPL and GOLD repairs in e90166e; ship-gate count 0 of 3. Reports from this session did not consult
AXION SharePoint.

- SPX, false stall: an analyst inspected, scanned and prepared the series, and the lead forecast from the analyst's saved
  `series_prepared.json` (health ok, data_inspected passed). The checklist item "inspect the data" still read todo, because it
  counted only the lead's own inspection calls, and all of those had failed (`scan.json` holds `findings` as a list, which the
  cells read as a dict). The lead's finish was refused for that item, it retried the same failing cell, then sent
  `inspect_data` on a file that was not there, and the run stopped as stalled with a finished forecast. The item now reads
  the same evidence as data_inspected: an inspection by anyone in the mission, including a sub-agent, or a forecast on a series
  file a sandbox run saved. A sub-agent's failed cell still does not count.

## Round 20261211-081915 on e90166e: 2 of 4

AURATE (31 minutes) and EPL (14) verified. GOLD 947d758b `partial_unverified` (`unverified_figures`) and SPX bf1a80fe
`partial_unverified` (`blocked_by_check`). The sha predates the SPX stall repair in 915c324; ship-gate count 0 of 3. Reports
from this session did not consult AXION SharePoint.

- SPX, false refusal: answer_shift_count_matches read "**four level shifts** (...) and one variance regime change" as one
  level shift against the scan's four, because an adjective may sit between the count and the noun. A change in variance or
  volatility is a different scan finding; those words no longer pass as the adjective. "Two unexplained regime shifts" and
  dated shifts are still read as before.
- GOLD, false refusal: the evaluator said met, and the loop held the answer back for one figure, "$5,500", in an
  outside-context line. The outside check after the loop removed that line (the page said $5,598), so the delivered answer
  had no unsupported figure, but the stale list kept it partial. When the final grounding finds nothing unsupported and the
  answer was held back only for figures, the list is cleared and the answer passes; any other partial reason stands.

## Round 20261211-090251 on 915c324: 3 of 4

EPL (20 minutes), GOLD (37) and SPX (41) verified, so the SPX stall repair held and its mission passed. AURATE 6f74807d
`partial_unverified` (`stalled`, 59 minutes). The sha predates the repairs in a1f60f9; ship-gate count 0 of 3. Reports from
this session did not consult AXION SharePoint.

- AURATE, false stall: the evaluator passed the answer twice, but the fundamentals check still held the finish for families the
  driver map had not recorded. The lead then sent eleven driver_map records citing its researchers ("sub-agent a1, step 5",
  "web_fetch step 71, source S2"), and every one was refused before it ran. The driver-evidence trace read only text, while the
  scenario_forecast trace already took a cited step, sub-agent or source id. The lead re-fetched pages that had answered 403 or
  repeated, and the run stopped as stalled. Driver findings now trace by the same three tests as scenarios, in one predicate
  that serves both the refusal and driver_state. A page no call fetched, and a sub-agent the mission never ran, are still
  refused; replayed on the stored history, the last four records pass and the records citing unfetched pages are still refused.

## Round 20261211-100140 on a1f60f9: 2 of 4

EPL (38 minutes) and SPX (39) verified. AURATE ecc1a447 `partial_unverified` (`blocked_by_check`) and GOLD 9e392559
`partial_unverified` (`unverified_figures`). The sha predates the driver-trace repair in 55a2c57; ship-gate count 0 of 3.
Reports from this session did not consult AXION SharePoint.

- AURATE, correct refusal and its cause: the answer gave 4.35% as November 2026's cash rate, which was 4.83 (4.35 is July's),
  and then built a "series misses the November decision" story on it. answer_latest_value was right. inspect_data listed the
  last five rows from July with no single newest value; the profile now names the newest dated row (date and values) as the
  latest value and the data end to state. A long table, with a grouping column, gets none.
- AURATE, false refusal beside it: release_figures_match_calendar read "| Trimmed-mean inflation (y/y) | 3.5% (RBA SMP Nov
  2026) | Higher inflation -> higher cash rate |" as a cash-rate figure against the 4.85% decision, because the row named
  the cash rate as the effect. A figure is now the release's only when the release's name comes before it (within 80
  characters, no other percentage between) or right after it ("4.60% cash rate").
- GOLD, false refusal: the page printed "475,000 to 525,000 ounces" and the answer wrote "475-525 koz"; 525 was the one
  unverified figure. A scale-prefixed unit (koz, Moz, kt, kb/d) now scales its number, and both ends of a range, in the
  answer and the evidence alike. The stored answer grounds; a wrong end of the range still fails.

## Round 20261211-104246 on 55a2c57: 4 of 4

AURATE (33 minutes), EPL (25), GOLD (71) and SPX (33) verified; AURATE's driver-trace repair held. The repairs in 1016081
(from round 20261211-100140) are not in this sha, so it does not count toward the ship gate, which needs three consecutive 4
of 4 rounds on a sha holding every repair: count 0 of 3, and the round on 1016081 is the first that can count. Reports from
this session did not consult AXION SharePoint.

## Round 20261211-115334 on 1016081: 4 of 4

AURATE (40 minutes), EPL (42), GOLD (38) and SPX (34) verified. The sha holds every repair to date; ship gate 1 of 3. Reports
from this session did not consult AXION SharePoint.

## FreeRouter research services (owner request, 2026-12-11)

The FreeRouter gateway now serves web search (Exa, Tavily, Firecrawl), a page reader (Jina Reader) and passage reranking
beside its chat models. `research/freerouter.py` is the client: the key comes from `FREEROUTE_API_KEY` in the environment
or `.env` and never enters a log, a ledger row or an error. Each service has a daily budget kept in
`data/freerouter/budget.json` (search 40, reader 200, rerank 300, overridable with `PROPHET_FR_<SERVICE>_PER_DAY`), and a
background caller stops short of it by a reserve (15, 40, 50) kept for interactive questions. A 429 rests the model for its
Retry-After (an exhausted provider quota, a 402 or a 403 for an hour), and the next search model is tried.

- Search: `freerouter` is a search backend. A mission asks it last, after the free engines found nothing; a quick answer
  in the chat asks it first (`web_research` with the code-only `_premium_search` flag). `PROPHET_FR_SEARCH=first|off`
  overrides the order.
- Reader: when a direct fetch is refused (401, 403, 406, 429, 451), meets a bot, consent or login wall, finds a PDF, or
  reads no text, `fetch_page` reads the page through the reader and labels the page as read that way. A 404, a robots
  rule, a refused address and a timeout are not sent to it.
- Measured on 2026-12-11 (live): an Exa search for the December RBA decision returned the RBA media release first, dated
  2026-12-08, in 4 s. The RBA's November SMP PDF, refused directly as a PDF, came back through the reader as 263,796
  characters. The NAB survey page answered 403 to both. One chat question with FreeRouter first spent 12 searches,
  because the follow-up searches fell through the free engines to FreeRouter; the reserve now keeps such fallbacks from
  spending the searches held for questions.
- Rerank: `select_passages` takes a reranker for the word-matched passages of a long page, and a chat answer uses
  FreeRouter's only with `PROPHET_FR_RERANK=1`. Measured on the November SMP: for "trimmed mean inflation by end 2027" word
  scores and the 8b reranker chose the same passage, which holds the answer; for "unemployment rate forecast 2027" the 8b
  reranker put a page header first. Calls took 3 s (1b) and 14 to 17 s (8b), and the 1b model barely separated a relevant
  passage from an unrelated one (0.034 against 0.022). Not on by default until it shows a gain. Tavily and Firecrawl
  answered 429 to this key during the first probe.

Missions now reach FreeRouter only as the last search backend and as the fetch fallback above. The next panel rounds run on
this behaviour; a round's partial missions will say whether it helped or hurt. Reports from this session did not consult
AXION SharePoint.

## Round 20261211-123523 on b70f7b6: 4 of 4

AURATE (49 minutes), EPL (27), GOLD (35) and SPX (44) verified. b70f7b6 holds every repair to date (it is 1016081 with a log
entry); ship gate 2 of 3. The next round runs on 9ad398c, the first with FreeRouter's search and page reader. Reports from
this session did not consult AXION SharePoint.

## Round 20261211-132427 on 9ad398c: 4 of 4, ship gate met

AURATE (40 minutes), EPL (19), GOLD (45) and SPX (40) verified, on the first sha with FreeRouter's search and page reader.
9ad398c holds every repair to date. With rounds 115334 (1016081) and 123523 (b70f7b6) this is the third consecutive 4 of 4
round on a sha holding every repair: ship gate 3 of 3.

FreeRouter use for the day after this round (data/freerouter/budget.json, which also counts the live probes): 25 searches,
the background cap (40 less the reserve of 15), so later mission fallbacks get none until tomorrow while chat questions keep
15; 115 page reads of 200; 6 reranks. At this rate a second round in a day spends the background reads (160) too; the free
paths then answer alone, as before the integration. Reports from this session did not consult AXION SharePoint.

## Round 20261211-140936 on 9580b98: 4 of 4

AURATE (37 minutes), EPL (18), GOLD (40) and SPX (41) verified; four consecutive 4 of 4 rounds. The page reader reached its
background cap (160 of 200 reads) during this round, as forecast, and searches stayed at the cap of 25, so the round's
later research ran on the free paths. Reports from this session did not consult AXION SharePoint.

## Round 20261211-145029 on 89302d8: 4 of 4

AURATE (44 minutes), EPL (29), GOLD (32) and SPX (44) verified; five consecutive 4 of 4 rounds. FreeRouter's background
search and page-read caps were spent before the round started, so it ran on the free paths. Reports from this session did
not consult AXION SharePoint.

## Round 20261211-153424 on f875670: 3 of 4

AURATE (27 minutes), EPL (30) and SPX (47) verified. GOLD ended partial at 47 minutes, the streak of five ending, with three
checks refusing, each correctly:

- `market_probability_traced`: a scenario "Fed cuts faster than priced" carried 0.15 labelled market, citing Kalshi's
  "Above 4.25%: 72.0%" for January 2027. 0.15 is no price that contract prints; it was derived. The owner's rule of
  2026-12-09 is that a market label must match a stored price, so the refusal stands and the probability is not relabelled
  automatically (that would change a delivered number).
- `driver_transmission`: two of the three required families (investment flows, supply) had a size traced to their cited
  page; real rates, the dollar, policy and inflation said "magnitude not established".
- `unverified_figures`: "debt/GDP 122%" in the fiscal driver came from a sub-agent's findings. None of the mission's 20 tool
  results containing 122 prints it as a percentage (checked read-only in the panel database), so it came from model memory
  and the grounding check was right.

No code change: the checks held, and the misses are the agent's within its time. Reports from this session did not consult
AXION SharePoint.

## Round 20261211-162152 on 885d0be: 0 of 4

All four ended partial (AURATE 52 minutes, EPL 99, GOLD 41, SPX 64). FreeRouter's search budget, interactive reserve
included, was spent before the round, so its research ran on the free paths. Two refusals were check defects, both repaired:

- GOLD (`market_probability_traced`): "Fed funds rate at or below 4.25% after the Jan 2027 meeting" at 0.28 is exactly one
  minus Kalshi's "Above 4.25%: 72.0%", named as its side of the contract, which the check accepts. Its evidence read
  "Kalshi fed funds rate markets step 10"; the step pattern took "markets" for the tool, so the prediction_markets call at
  step 10 was never matched. A word that is a whole part of the tool's name now names it.
- EPL (`answer_real_series`): "`out/series.json` — per-club simulation series" in the list of files was read as invented
  data standing in for a real series. A file-list line describing a simulation's own output is skipped.

Three were the agent's errors, refused correctly:

- AURATE (`answer_shift_dates_match`): "Scan flagged ... a level shift in 2008, and a level shift in 2020"; the saved
  scan's breaks are 1992, 2008, 2013 and 2023. The grounding code from before 885d0be extracts the same dates, so the E7
  repair did not cause this.
- EPL (`unverified_figures`): "Simulation: 200,000 season paths"; simulate_season ran 10,000.
- SPX (`driver_transmission`): two of three required families sized, as GOLD in round 153424.

Reports from this session did not consult AXION SharePoint.

## Round 20261211-180115 on cc25867: 1 of 4

GOLD (61 minutes) verified. The three partials were refused correctly; no check defect found:

- AURATE (`unverified_figures`, 53 minutes): "112.3" and "118.5", commodity price figures that no tool output printed; the
  sandbox call meant to compute them failed on a JSON path and the lead finished without them.
- EPL (55 minutes): `unverified_figures` "0.6539" as the model's Brier score, which no stored result holds (simulate_season
  stores 0.6388 to 0.6452 for the model, 0.6667 and 0.6638 for the baselines, both quoted correctly); `driver_transmission`
  cited sizes 1.68 and 1.50 to the football-data CSV and Transfermarkt pages, while 1.68 is printed by a different download.
- SPX (`answer_market_price`, 49 minutes): "2027 year-end at 8,400-8,599.99 (12.0%)" quoted a thin row (volume 1,299) of a
  Kalshi event whose prices do not sum coherently; thin rows are not quoted as market prices.

This round ran before 08dc5b1 (the citation and file-list repairs); the round on 08dc5b1 started at 19:02. Reports from
this session did not consult AXION SharePoint.

## Round 20261211-190227 on 08dc5b1: interrupted

The session that ran the panel loop ended at 19:02, a minute into this round, and took the loop and its API with it. No
mission wrote a record; the four stayed "running" in the database until the API next started and marked them interrupted.
The loop was restarted at 21:04 on 6971b2c.

## Round 20261211-210430 on 6971b2c: 4 of 4

All four verified (AURATE 47 minutes, EPL 78, GOLD 72, SPX 44): the first round with both repairs from round 162152 (the
citation tool-name match and the simulation file-list line). The repairs of the evening (pre-written answers rewritten
without refused figures, fb8b536; thin market range prices taken out, 35e75a4) reach the panel from the next round. Reports
from this session did not consult AXION SharePoint.

## Round 20261211-222220 on 35e75a4: 3 of 4

AURATE, EPL and SPX verified. GOLD ddd83c1e (52 minutes) ended partial on unverified figures. Three were a check defect: the
level shifts 2009-11-01, 2020-04-01 and 2025-02-01 are in the saved out/scan.json, but the call's printed output was cut after
the first, so the figure check could not see them. Two were the agent's: "106.2" (dollar index) and "694" (tonnes of
central-bank buying), taken out of the pre-written answers by fb8b536 and put back by the write-up composed afresh after the
refused-finish limit. Both repaired in f15fb9b.

## Round 20261211-231624 on edb3a47: 4 of 4

All four verified (AURATE 39 minutes, EPL 33, GOLD 65, SPX 87). This round carried fb8b536 (pre-written answers rewritten
without refused figures) and 35e75a4 (thin market range prices taken out). The next round runs on befb92b, which adds f15fb9b
and the quick-answer date fix. Reports from this session did not consult AXION SharePoint.

## Round 20261212-004346 on befb92b: 4 of 4

All four verified (AURATE 50 minutes, EPL 45, GOLD 34, SPX 36), the first round with every repair of 11 December
(fb8b536, 35e75a4, f15fb9b, befb92b). Three rounds in a row now pass 4 of 4 or have their one failure repaired. Reports from this
session did not consult AXION SharePoint.

## Round 20261212-013330 on 18c7c0b: 3 of 4

EPL, GOLD and SPX verified. AURATE 71634eb6 (54 minutes) was refused correctly on `answer_shift_dates_match`: "A level shift
in 2008 and a regime change in 2020 were detected by the scan", where the saved scan's breaks are 1992-04-30, 2008-12-31,
2013-08-31 and 2023-02-28 and nothing in it is dated 2020. The same invention as round 162152 ("a level shift in 2020"). The
composer was never told the saved scan's dates; it is now, with the instruction that a change at any other date was not
found by the scan. Reports from this session did not consult AXION SharePoint.

## Round 20261212-022758 on a237415: 4 of 4

All four verified (AURATE 39 minutes, EPL 35, GOLD 50, SPX 65). Of the last five rounds, four passed 4 of 4 and the fifth's one
partial (AURATE's 2020 shift) is addressed in 174ef66, which the next round runs on. Reports from this session did not consult
AXION SharePoint.

## Round 20261212-033325 on 174ef66: 3 of 4

AURATE (43 minutes, the first round with the scan-date prompt of 174ef66), GOLD and SPX verified. EPL ca923a4c (71 minutes) was
refused correctly on `driver_transmission`: 0 of 2 league families sized, 0 of 1 countered. The lead re-recorded eight families
twice after the check named the gap, with no magnitude, lag or counter. Two defects made it harder than it should have been:
`sized` read only text, so a size printed by the step a finding cites ("simulate_season step 7", as every tested league family
did) could not count, although the finding trace already reads cited steps; and the unit list had no goals or per-match, so
"-0.08 log goals per match" was not a size. The remedy also named elasticities and policy rules; a league now gets the sizes
its own season simulation prints. Reports from this session did not consult AXION SharePoint.

## Round 20261212-044447 on 230a089: 4 of 4

All four verified (AURATE 57 minutes, EPL 23, GOLD 48, SPX 51). AURATE ran the scan-date prompt of 174ef66 again and passed. Of
the last seven rounds, five passed 4 of 4 and each of the other two had one partial, both repaired (174ef66, b4dc6e5). Reports
from this session did not consult AXION SharePoint.

## Round 20261212-054142 on b4dc6e5: 3 of 4

AURATE, EPL (26 minutes, the first with b4dc6e5's league sizes) and GOLD verified. SPX 1be29e39 (45 minutes) ended stalled on
scenario_forecast: "Elevated policy uncertainty (EPU high regime)" carried shift_pct 0 and band_scale 1.3, the refusal said only
that a shift of 0 is the base case, and the lead re-sent the same call. A scenario must still move the median (M10-6, unchanged);
the refusal now says a band alone is not a scenario and to leave it out and name the wider range in the answer. The stall answer
also quoted the last-step 90% as 11,970 where the pack printed 11,969.0; the figure check refused it correctly and the one
rewrite kept it. Reports from this session did not consult AXION SharePoint.

## Round 20261212-062633 on e6f1d39: 3 of 4

AURATE, GOLD and SPX verified. EPL 3e4ba108 (44 minutes) ended stalled: the lead asked four times for the 2025/26 results file
(football-data.co.uk 2526/E0.csv) when the mission already held its ten files. The refusal named no file held and no other
route. It now lists the files held, says not to ask again, and names web_fetch for a table that is not among them. Reports from
this session did not consult AXION SharePoint.

## Round 20261212-071515 on 22b4672: 2 of 4

GOLD and SPX verified. Both partials were check defects, not agent errors:

- AURATE bda1b3b1 (40 minutes) listed the scan's four dates exactly; "(easing cycles in the 1990s rec...)" beside them was
  read as a level shift in 1990. A decade now spans its ten years (1990 to 1999 holds the 1992 break); "post-1970s" is still
  read and still blocks when no break lies in that decade.
- EPL 29cb3542 (30 minutes) wrote "994 matches with goals and bookmaker prices; 0 xG pairs", the simulation's own count, and
  `league_claims_match_fit` read it as a claim that xG was used. A stated zero count ("0 xG", "zero") now negates as "no" does.

Both stored answers pass the repaired checks. Reports from this session did not consult AXION SharePoint.

## Round 20261212-080021 on fe1cc8c: 4 of 4

All four verified, the fastest round today (AURATE 34 minutes, EPL 18, GOLD 34, SPX 40). It ran the band-only refusal (22b4672)
and the file-budget refusal (fe1cc8c). Reports from this session did not consult AXION SharePoint.

## Round 20261212-084019 on 8540144: 3 of 4

AURATE, EPL and GOLD verified (the decade and zero-count repairs of 8540144 blocked nothing they should not). SPX 2c365f82
(44 minutes) was refused correctly on `driver_transmission`: 2 of 3 families sized (concentration_themes, volatility); earnings,
geopolitics and fiscal policy were recorded "not quantified". The lead tried to finish five times and never went after a size.
The harness sent researchers for uncovered dimensions but none for sizes. It now sends one sizing researcher per mission when
every dimension is covered and fewer families are sized than the check asks: the unsized families' size searches (SIZE_QUERIES),
a driver_map record with the page that prints the size, and "not sized" for a family no page sizes. Reports from this session
did not consult AXION SharePoint.

## Round 20261212-092437 on c3b4a63: 4 of 4

All four verified (AURATE 41 minutes, GOLD 47, SPX 47, EPL 70). SPX passed `driver_transmission` without the sizing researcher,
which first runs in the next round. EPL was the slowest: 20 sub-agents, 349 tool calls. Most re-sends were sound (a successor for
a stalled lane, a squad-value retry by club pages after the league page gave only totals). One was not: the lead sent a researcher
lane to "use" football-data's E0.csv and return xG, shots and goals per match for each club. A researcher has no sandbox: a1
repeated a fetch until it stalled, and its successor a5 reported "no computation tool", 45 calls on a table one sandbox cell
computes from a file the mission held. A lane brief that tells a researcher to use, read or load a data file (csv, xlsx, parquet)
and asks for computed figures (per match, averages, totals, group by) is now refused with "send it as agent_type analyst, or
compute it yourself with sandbox_python". A brief that only names where a series lives is not refused; none of the 98 harness
briefs is. Reports from this session did not consult AXION SharePoint.

## Round 20261212-103457 on e9648a1: 4 of 4

All four verified (EPL 18 minutes, GOLD 32, AURATE 37, SPX 46). The sizing researcher of e9648a1 was not sent: every mission
had enough families sized once its dimensions were covered. EPL ran four sub-agents against twenty in the round before. From the
next round on, the loop runs as the launchd agent `com.prophet.panelloop` (owner's choice, 2026-12-12), handed over in the gap
between rounds; its log is `~/Library/Logs/prophet-panel-loop.log`. Reports from this session did not consult AXION SharePoint.

## Round 20261212-112146 on 5fd856b: 4 of 4

The first round under launchd. All four verified (SPX 47 minutes, EPL 64, GOLD 64, AURATE 72); the compute-lane refusal of
5fd856b was not needed (no lane brief asked a researcher to compute from a file). AURATE was the slowest: 18 sub-agents, three
of whose lanes (RBA decisions, ABS data, financial conditions) stalled and were re-sent. Two causes, both repaired:

- rba.gov.au serves its statistical tables (statistics/tables/csv/f2-data.csv) as `application/octet-stream`. `web_fetch`
  refused each as "not text", although the files are UTF-8 CSV (the mission already held f2-data.csv as a download), and the
  lanes tried f02, f1, f1.1, f2, f3 and f4 in turn until they stalled. An octet-stream response at a `.csv`, `.json` or `.txt`
  address is now read as that text file; a ZIP or OLE body (xlsx, xls) behind the name is still refused as binary, and any
  other declared type is kept.
- Successor lane a18 finished twice with "No monthly financial conditions series ... have been retrieved", every criterion
  not_met and no figure or finding. The second refusal made it "met with limits" (Mission 16 rule), and a met successor
  supersedes its predecessor, so a14's partial report (the pages it read) was marked as replaced by a report that held
  nothing. A refused finish whose evaluation marks every criterion not_met and lists no figure or finding is no longer met
  with limits; after the second refusal the lane hands back its partial report. A refusal with no criteria marks, or with any
  criterion met or unavailable, or any figure or finding, keeps the Mission 16 rule.

Reports from this session did not consult AXION SharePoint.

## Round 20261212-123401 on 610770e: 4 of 4

All four verified (EPL 24 minutes, AURATE 36, SPX 43, GOLD 45), the round 45 minutes against 72 before. Each mission ran only
its harness researchers (five to seven sub-agents); the lead sent no lanes, so none stalled and no successor was needed. No page
was refused as "not text" and no lane brief was refused. Nothing to repair; the octet-stream CSV and empty-lane repairs of
bf718bd run first in the next round. Reports from this session did not consult AXION SharePoint.

## Round 20261212-131838 on bf718bd: 4 of 4

All four verified (GOLD 30 minutes, EPL 31, AURATE 36, SPX 45). No lane stalled or needed a successor; EPL's one partial lane
(a4, Premier League cost and PSR rules) found no readable primary page (consent wall) and was handed back partial after two
refused finishes, as it should be. No lane fetched an RBA table, so the octet-stream CSV repair has not yet run live. AURATE
showed a harness defect that costs every labour search: the registry's primary page for the labour family,
data.api.abs.gov.au's labour force table (`?format=csv`), answers `application/vnd.sdmx.data+csv`. `web_fetch` refused it as
"not text" and remembered the refusal for a day, so 20 calls in this mission were refused from memory. A `+csv` or `+json`
structured-syntax suffix (RFC 6839) is now read as CSV or JSON, and a remembered "not text" failure for a type the reader now
reads (this one, or an octet-stream `.csv`) is fetched again rather than held for its day. Reports from this session did not
consult AXION SharePoint.

## Round 20261212-140407 on ffe32dd: 3 of 4

AURATE, EPL and SPX verified (AURATE 40 minutes, SPX 49, EPL 61). AURATE still met the remembered ABS `+csv` refusals (18),
as this round ran before 4513fa4. GOLD (49 minutes) ended partial on `answer_total_withheld`, a false block: the pack withheld
the total because the gold price is a level, and the answer's data-gaps list said "India Q3 2026 jewellery demand in tonnes
(only total India demand 162 t available)". The check read "total ... 162" as the price's total over the horizon. A total over
the horizon of a positive level series is at least its smallest forecast value ($3,612 here), so for a single series whose
pack table is all positive, a "total" sentence whose figures all fall below that floor is now read as the total of something
else. A horizon total ($49,200) or a figure at the forecast's scale still blocks; a series that can go negative, or a pack
without a table, keeps the old reading. Reports from this session did not consult AXION SharePoint.

## Round 20261212-150513 on 4513fa4: 3 of 4

AURATE, SPX and EPL verified (AURATE 36 minutes, SPX 49, EPL 64; EPL ran 24 sub-agents). The ABS `+csv` refusals are gone:
no page in the round was refused as "not text". GOLD (39 minutes) ended partial on `model_probability_traced`, a correct
check: the lead labelled "Growth weakens, Fed cuts" 0.25 as `model`, while recession_probability gave 0.114 (NFCI; the
T10Y3M reading of 0.264 has negative skill). It tried to relabel it as judgement, but the judgement budget refused the call
(0.089 nats against 0.05) and named the probabilities to send (0.055 each); the lead finished instead of re-sending, the
evaluator took its word that the judgement branches were "capped at 5.5%", and the check, reading the stored scenarios,
blocked. That finish was the last step of the part. A "not met" verdict on a part's last step is a checkpoint and the next
part goes on; a "met" verdict that a check then blocks ended partial, so the fix the check named never got its turn. For the
lead, a check that blocks the last step (or a spent tool budget) is now a checkpoint with the check's reason, under the same
MAX_CONTRACT_BLOCKS bound; the next part replays to that step and the block goes to the planner as work to do. A person who
asked to finish now still gets the partial answer. Reports from this session did not consult AXION SharePoint.

## Round 20261212-160928 on ca5bf7d: 3 of 4

AURATE, EPL and SPX verified (EPL 26 minutes, AURATE 33, SPX 40). GOLD (40 minutes) stalled on scenario_forecast. Kalshi priced
"Fed funds rate above 4.25% by Jan 27 2027" at 0.745; with the recession model's 0.114 and a 0.1 judgement branch the
scenarios held 0.96, above the 0.95 cap. The refusal said "a scenario that holds nearly all the weight is the base case ...
drop it, or lower the weights". The lead lowered the market probability to 0.25, the evaluator rightly refused a market label
that no longer matched the stored price, the lead put 0.745 back, and the two refusals alternated until the repeat rule
stopped the mission. Both rules are right; the advice was not specific. The refusal now names the scenario: one holding at
least the base floor (0.50) by itself is the outcome expected, so it is dropped from the scenarios and stated in the answer as
support for the base case, and a market or model probability is never to be lowered ("it must match its source"). When only
judgement pushes the total over, the refusal gives the room left for it. The caps themselves are unchanged. Reports from this
session did not consult AXION SharePoint.

## Round 20261212-164932 on e890f7d: 4 of 4

All four verified (EPL 33 minutes, SPX 40, GOLD 54, AURATE 58). Each mission continued once on its part's time allowance
(`max_seconds`); none reached the new checkpoint for a check blocking the last step, so that path has not yet run live. GOLD
sent six lanes and all six were met; no page was refused as "not text" and no scenario set left no base case. Nothing to
repair; the base-case refusal of 04e5509 runs first in the next round. Reports from this session did not consult AXION
SharePoint.

## Round 20261212-174739 on 04e5509: 3 of 4

EPL, GOLD and SPX verified (GOLD 43 minutes, SPX 45, EPL 52); no scenario set left no base case, so the base-case refusal of
04e5509 did not run. AURATE (45 minutes) ended `not_settled`: the model evaluator refused the last two finishes because the
answer gave the five-year 10-90 range as "1.71% to 7.63%" while the pack holds 1.7119... and 7.6259..., and because the driver
table recorded some families "not quantified". The deterministic figure check accepts both rounded figures (`unverified`
returns nothing), and "not quantified" with the pages searched is the recorded design for a family no page sizes; the evaluator
contradicted two rules the deterministic layer owns, and the run reached the end of its steps. Not repaired by a further
override: it is the evaluator-authority item of the architecture review of 2026-12-12 (the evaluator is to receive the
deterministic verdicts as settled facts and judge only what no check covers). Reports from this session did not consult AXION
SharePoint.

## Panel corpus (architecture review epic 1, chosen by the owner 2026-12-12)

The architecture review of 2026-12-12 (`ARCHITECTURE_REVIEW_20261212.md`, plan in `plan_20261212_architecture/`) found that 25
of the 49 fixes since 2026-12-10 repaired a check that blocked a correct answer, each tested against one hand-written sentence,
while the panel loop deleted the answers that would show the effect. The owner chose to build the corpus first.

- `prophet_agent.panel_corpus` keeps each panel mission as `data/panel_corpus/<round>/<key>.json.gz`: the mission as the API
  returned it, the panel record, the commit the API served, and the sandbox folders its tool results name (small files whole;
  Python sources and files over 2 MB listed by size and sha256). Key-shaped strings are redacted; archiving is idempotent.
  Seeded from every stored mission: 101 missions, 113 MB.
- `research_panel.py` keeps its round at the end of each round, before the panel loop can clean it (it is started afresh each
  round, so no loop restart is needed). Round 20261212-183947 started before the hook and is seeded by hand.
- `prophet_agent.corpus_check` re-runs check_answer, prediction_checks, horizon_checks, check_evidence and the figure check over
  every kept mission (8 workers, 145-177 s) and compares with `tests/prophet_agent/corpus_expectations.json`; it runs in
  `scripts/check.sh` after pytest. Two runs gave identical verdicts. New rounds join by a reviewed `--add-new`.
- Baseline (measured): 73 of 74 stored met answers are blocked today. Causes: sandbox folders deleted before the corpus existed
  (analysis_ledger and deliverable_exists, 52), checks added after 6 December (driver_transmission 71, fundamentals_covered 48),
  and the delivered text. Of the three answers verified in round 20261212-174739, SPX fails on its code-written market block
  (7,181 and 7,557; answer_market_range_matches_benchmark) and GOLD on its code-written driver table (a truncated cell read as a
  horizon total; "$635 billion" of debt read as an unsupported figure). These blocks are appended after the checks run, which
  is the next epic (check the delivered text).

Gate: 4,816 passed, 6 skipped; corpus check PASS on 101 missions. Reports from this session did not consult AXION SharePoint.

## Round 20261212-183947 on 49c654d: 4 of 4

All four verified (EPL 30 minutes, GOLD 39, SPX 42, AURATE 48). The round started before the corpus hook, so it was kept by
`panel_corpus seed` before the loop could clean it (corpus: 105 missions) and its verdicts were added to the expectations after
review. The corpus check flags SPX again on code-written blocks: the market block's range (7,176; 6,661 to 7,544) fails
answer_market_range_matches_benchmark and the figure check, and a truncated driver-table cell fails answer_causes_cited. EPL's
"2027-02-01" (transfer window close, in the model's "what would change the view") is not supported by the figure check run on
the stored evidence. Next: the delivered-text epic. Reports from this session did not consult AXION SharePoint.

## Delivered text (architecture review epic 2)

- `market_block.bracket_quantiles` is now the one reading of a bracket market's median and 10-90% range. The market sentence is
  written from it, `check_market_ranges` accepts its range, and the figure check takes its quantiles as computed figures. On the
  corpus, SPX in rounds 174739 and 183947 no longer fails on its own market sentence (7,176 or 7,181; 6,661 to 7,557).
- The corpus check now runs every check on the text the model wrote (up to the first code-written block), with the pages the
  mission read added to the figure check as the goal loop adds them, and gives the code-written blocks the market-range and
  figure checks. A block that disagrees with the sources is a code defect and fails the gate. The driver view block is not
  given the figure check: it quotes stored driver_map entries verbatim (GOLD 174739's "~$635 billion over 71 days" is a
  sub-agent's own subtraction, checked against its cited page when the call was made, and in no tool result).
- Re-baseline reviewed: 8 verdict changes. Seven flags left (SPX market range twice and its three figures, the driver-table
  misreads in SPX and GOLD, GOLD's 635) because they were on code-written blocks; one appeared (AURATE 174739 members_stated,
  now read on the model's text as the loop read it; that mission ended partial). No code-written block fails across 105 kept
  missions. The corpus check takes about 330 s with the page text added.

Gate: 4,823 passed, 6 skipped; corpus check PASS on 105 missions. Reports from this session did not consult AXION SharePoint.

## Crashed checks are reported (architecture review story S-delivered-3)

`prediction_checks` turned an exception in any of its 37 checks into "no finding", so a broken check passed every answer and
nothing recorded it. A crash is now a warn-level `check_error` naming the check and the exception; the goal loop writes it once
as a `check.error` event, and the corpus check keeps it in each verdict, so a check that starts or stops raising fails the gate.
It does not block a finish: whether a check's crash blocks is a per-check policy still to decide. Measured on the corpus: no
check raises on any of the 105 kept missions. Gate: 4,827 passed, 6 skipped; corpus check PASS (400 s while a panel round ran).
Reports from this session did not consult AXION SharePoint.

## Round 20261212-192749 on 01cd769: 4 of 4; evaluator.v16 replayed

All four verified (EPL 47 minutes, AURATE 52, GOLD 54, SPX 54). The round was the first kept by the corpus hook itself ("kept 4
missions of 20261212-192749 in the panel corpus"); its four answers are clean on every check, code-written blocks included.

Evaluator authority (architecture review epic 3; the owner chose a replay over the kept missions before the panel uses it):

- `evaluator.v16` is v15 plus "Settled by the checks": the evaluator is told a listed fact is not its to judge.
  `goal.settled_facts` lists, ahead of the written draft, each blocking check that passed on it (a check that failed on any
  call is not listed), the figure check when every figure is supported, and the sections code appends after the verdict. The
  goal loop gives the block only when the evaluator prompt is v16 or later; the panel stays on v15 until the owner decides.
- `scripts/workflows/evaluator_replay.py` rebuilds each finish with a written draft (precompose:d0:i beside eval:d0:i) from a
  kept mission and asks both versions the same input with the live model chain. Over today's 33 cases: v15 refused 20, v16
  refused 13, 7 disagreements, all v15 refused and v16 accepted, none the other way. Reviewed by hand: three refusals
  contradicted a check that passed or misread the draft (AURATE 41 set trimmed-mean inflation against the cash rate; EPL 9
  demanded fundamentals_covered, which passed; SPX 174739/26 said the answer named the wrong rule, but it named "historical-mean
  drift (MASE 4.60)" correctly); one demanded a driver family the research had searched for and not found, which v15's own
  "Research that found nothing" rules out (EPL 18); three rest on the rebuilt input (a file or a later evaluation v15 saw as
  missing). Where real work was missing both refused (SPX 174739/29: the required scenarios were never run). The rebuilt input
  makes the checks' clean/flagged label unusable (every case labelled flagged), so the cases were reviewed by hand. Output:
  `data/evaluator_replay/20261212-202537.jsonl`.
- The figure check's typed-number pass was quadratic (each code call rebuilt the numbers of every earlier output; 95 million
  keys and two minutes for GOLD 20261205-150339, which timed out in the gate under load). The seen numbers now grow as the run
  goes: same verdicts on all 109 kept missions, the corpus check down from 503 s to 204 s, and the same saving on every finish
  in the goal loop. A mission that times out in the parallel pass is checked again alone with four times the limit.

Gate: 4,834 passed, 6 skipped; corpus check PASS on 109 missions. Reports from this session did not consult AXION SharePoint.

## Rounds 20261212-202316, 212535 and 220954; evaluator.v16 released

- 202316 on f4760b6: 4 of 4 (AURATE 40 minutes, EPL 62, GOLD 40, SPX 51).
- 212535 on 2dc7e80: 3 of 4. AURATE ended partial on a stall. Its commodities researcher (a10) guessed an RBA speech address
  (speech-2026-11-18.html) that answered HTTP 404. The lead cited it in a driver_map finding, and the refusal told it to
  "fetch the page first", which the fetch guard refuses for an address that already answered 404. The lead alternated between
  the two refusals (plans 30 to 39) until the stall rule ended the mission. Repair: `driver_evidence_refusal` names every
  cited address a fetch of the mission failed on (`failed_addresses`, sub-agents included) as one that cannot be cited, says
  to cite a returned source or leave the finding out, and no longer gives the fetch advice when every loose finding cites a
  failed address.
- 220954 on 2dc7e80: 4 of 4 (AURATE 34 minutes, EPL 24, GOLD 33, SPX 52); all four clean on every corpus check.

Corpus check repairs found by this gate:

- The figure check reads saved scan dates from `sandbox.runner.SANDBOX_ROOT` without being given a folder. Once the panel
  loop cleaned round 192749's live folder, GOLD lost three break dates. A verdict now points both sandbox roots at the
  mission's restored files and restores them afterwards.
- A requirement met in a code-written block no longer blocks. Round 202316 AURATE states the market's forecast in the market
  block, so `market_stated` failed on the model's text alone. A check on the model text blocks only when it also fails on the
  delivered text. Three verdicts changed (174739 AURATE members_stated, 202316 AURATE market_stated, 212535 AURATE
  calibration_stated): each is a requirement the delivered answer meets in a code-written block.

Evaluator: the owner released evaluator.v16 after the reviewed replay. `prompts.CURRENT["evaluator"]` is v16 from this
commit, so the next round started after it is the first under v16. Its refusals and partials will be compared with today's
v15 rounds.

Gate: 4,838 passed, 6 skipped; corpus check PASS on 117 missions, plus 4 added from round 220954, all clean. Reports from
this session did not consult AXION SharePoint.

## Typed evaluator gaps (S-eval-2), replay in progress; the machine restarted

- `evaluator.v17` is v16 plus "Gaps". With not_met the evaluator returns up to six gaps, each with a kind (check, result,
  answer, evidence), what it refers to, and a detail. The schema carries them as an optional field (`eval_schema_for`), so a
  verdict without them stays valid and is judged as prose. `drop_settled_gaps` takes out each gap that refers to a check
  listed as settled on the written answer and records it as an `eval.gap_dropped` event. When every gap was a settled check,
  the refusal does not stand. `settled_facts` is now built from `settled_checks`, so the loop knows the settled check names.
  `prompts.CURRENT` stays v16 until the v16 against v17 replay is reviewed.
- The replay script now resumes a file a restart cut short (`--resume`), and `--summary` reads the versions from the file
  and counts typed gaps, dropped gaps and refusals that did not stand.
- First 22 replay cases (rounds 202316 to 220954): the two versions agree on 21. v17 typed its gaps in 9 of 12 refusals,
  none of them naming a settled check, so nothing was dropped. One case (202316 GOLD/23) was accepted by v16 and refused by
  v17 with no gaps.
- The machine restarted at about 23:31 on 2026-12-12. The round started at 23:02 on 2dc7e80 did not finish, so it is in
  neither rounds.jsonl nor the corpus (the corpus keeps finished rounds). launchd restarted the loop. Its first-model check
  failed once at 02:05, then answered.

Gate: 4,844 passed, 6 skipped; corpus check PASS on 121 missions. Reports from this session did not consult AXION SharePoint.

## v17 replay result; the four prose overrides retired (S-eval-3)

- v16 against v17 over all 59 finishes kept on 2026-12-12: both versions refused 28. v17 typed its gaps in 22 refusals and none
  named a settled check, so `drop_settled_gaps` changed no verdict. The 6 disagreements split 3 each way, which reads as model
  noise. In two of v17's refusals the evaluator disputed figures the settled list says matched (202316 GOLD/23, 174739
  SPX/26), but filed the gap as "answer" or "result" rather than naming "figures", so the drop rule could not apply. Owner
  decision (2026-12-13): keep v16 current; v17 stays on file.
- Caveat on the replay: in the replay both versions refused about half the finishes, while the live loop refused 8 of 69 lead
  evaluations in the same rounds. The rebuilt input (history cut at the step, files restored from the corpus) is harsher than
  the live one, so the replay compares versions with each other; its refusal rate is not a live refusal rate.
- The four prose overrides (`level_demand_misapplied`, `fundamentals_demand_misapplied`, `monthly_demand_misapplied`,
  `refusal_quotes_absent`) were applied to every one of the 54 lead refusals in the 121 kept missions. None of them changed a
  verdict. The fundamentals wording appeared in 7 refusals and quotes in 44, but each override's own condition failed every
  time, and the level and monthly wording never appeared. Owner decision (2026-12-13): retire all four. The functions, their
  patterns, call sites and the 9 tests that pinned them are removed. The two loop tests asserting that a level-sentence
  refusal still stands stay.
- First rounds on v16 (021555 to 074406, 8 rounds): 28 of 32 verified. The four partials are diagnosed in the next entry.

Gate: 4,835 passed, 6 skipped; corpus check PASS on 121 missions. Reports from this session did not consult AXION SharePoint.

## Partials of the first v16 rounds (035815 and 074406); rounds to 083516

Nine rounds on v16 (021555 to 083516): 32 of 36 verified. The four partials:

- 035815 AURATE (stalled): `save_series(df, value='FIRMMCRT', time='date')` died on an unexpected keyword, the planner tried
  `value_col=`/`time_col=` next, and the stall rule ended the mission. `save_series` now takes a frame's value and date
  columns as `value=`/`time=` (with `value_col`, `column`, `time_col`, `date_col` accepted as aliases). An unknown name is
  refused with the columns, and any other keyword with the hint. The aliases go through `**aliases`, so the generated sandbox
  catalogue stays under its budget.
- 035815 SPX (`answer_scores_match`): "based on NFCI reading -0.422 with positive Brier skill" (written with an en dash) read
  the index reading as a Brier score of 0.422. A decimal introduced as a reading or an index level is that reading. A Brier
  score no call stored still blocks.
- 074406 AURATE (`answer_shift_count_matches`): "9 entries covering level shifts, regime changes and scenario shifts" (the
  ledger's hypotheses) read as nine level shifts against the scan's four. A count of entries, records, tests or findings
  about shifts is not a shift count.
- 074406 GOLD: a correct block. A scenario labelled market at 0.25 cited Kalshi "Above 4.25%: 76.0%", and the answer gave an
  outlier share of 2.1% the scan never measured (it measured 0.0%, 3.1%, 5.3% and 12.8%). Both checks stand.

The corpus re-check now passes the two repaired answers. The 36 missions of rounds 021555 to 083516 are in the expectations
file. One delivered answer is flagged for follow-up: 045056 SPX (met) has an unsupported date (2027-05-05) and a code-written
view block that fails `answer_market_range_matches_benchmark`.

Gate: 4,845 passed, 6 skipped; corpus check PASS. Reports from this session did not consult AXION SharePoint.

## 045056 SPX: a bracket price in the driver view

The code-written driver view row "$6,500-$7,000: 46.5% (thin market)" is a Kalshi bracket quoted with its price (the lead
put it in a driver record's size). `answer_market_range_matches_benchmark` read it as a range given as the market's and
compared it with the 24-month implied range (5,276 to 10,350). A value pair followed by its own percentage (":", "=", "at"
or "(" then p%) is a bracket price, not a market range. A range the answer gives as the market's still blocks. The same
answer's "2027-05-05" FOMC date stays unsupported: the event calendar the mission stored holds the 27 January and 17 March
2027 meetings, not 5 May. It is a figure the live finish let through, left in the expectations as found.

Gate: 4,847 passed, 6 skipped; corpus check on 157 missions, one intended change accepted. Reports from this session did
not consult AXION SharePoint.

## The corpus keeps the page text the live check read; round 091703

- Corpus fidelity gap. The live figure check reads every page passage of the mission's web calls from the tool ledger
  (`goal._web_evidence`). The corpus rebuilt them from the act steps, which keep the planner's clipped view. On round
  091703 the ledger held 87,000 to 310,000 characters per mission against 10,000 to 49,000 in the act steps. A kept
  answer was therefore checked against far less text than its live finish, which may explain the unsupported 2027-05-05
  in 045056 SPX (its store rows were already deleted, so this cannot be confirmed).
- Repair (corpus schema 2): `panel_corpus.archive` copies the mission's ledger passages into the entry as
  `web_passages`. The panel loop deletes a round's notebooks only after the next round, so the missions are still in
  the store when the round's hook keeps them. `corpus_check.web_evidence` (and the evaluator replay) prefer them. The
  live loop and the corpus share one extraction (`goal.web_passages`). `python -m prophet_agent.panel_corpus backfill`
  adds the passages to kept entries the store still holds; it filled round 091703's four entries. Older entries keep the
  act-step rebuild.
- Round 091703 on c839e83: 3 of 4. SPX stalled: four cells read its save_series file as raw JSON and asked for a
  `values` key (KeyError: 'values'), while the file keeps its numbers under `series`. The series-shape hint, already
  given on KeyError 'series', is now given on KeyError 'values' too, and says the file has no 'values' key.

Gate: 4,851 passed, 6 skipped; corpus check PASS, plus round 091703 added (all clean). Reports from this session did not
consult AXION SharePoint.

## Round 095052: a rate base read as the cash rate

- Round 20261213-095052 on 13b5d5e: 2 of 4. Its entries already carry the ledger page passages (596k characters for
  AURATE), because the round's hook loaded the corpus code after 388f329 landed.
- AURATE: the stop names two gaps. One is genuine: 9 of 10 driver families had no sized push (driver_transmission). The
  other was a false positive: "0.25-0.5 pp trimmed-mean inflation per 10% ToT rise; cash rate ≈1.5× inflation gap" was
  refused against the 4.85 % decision. The topic window read "cash rate" 20 characters after "10%", across the clause
  break, and the row was rewritten in about 20 steps. Repair: a figure is the topic's when the topic follows it inside the
  same clause (no `; , . : | ( ) [ ]`, and, but, while, whereas or then between them), and a figure after "per" is a
  rate's base, not a level. The corpus re-check showed one more false positive the rule removes:
  20261206-083521 AURATE, "Unemployment jumped to 4.9% in October; 'cash rate cut still unlikely'". Expectation updated.
- GOLD: genuine. The answer called "the structural break at 1971" the largest in the series, while the scan found level
  shifts at 1979-05, 2009-11, 2020-04 and 2025-02 only. `answer_shift_dates_match` was right to refuse it.

Gate: 4,853 passed, 6 skipped; corpus check PASS after the reviewed update, plus round 095052 added. AXION SharePoint
was not consulted.

## Round 110956: 4 of 4; the hook keeps the page text by itself

- Round 20261213-110956 on 388f329: all four done_verified, in 60 minutes (AURATE 41, EPL 24, GOLD 60, SPX 47).
- The round's hook wrote schema 2 entries with the ledger page passages (AURATE 638, EPL 271, GOLD 475, SPX 672), with
  no backfill. The corpus check now reads the same page text as the live figure check, for every round from here on.
- All four re-check clean on the corpus; verdicts added. The expectations change is data only, so the gate was not re-run.
  AXION SharePoint was not consulted.

## Round 121020: played-match xG labelled "simulation data"

- Round 20261213-121020 on 6fda6b1: 3 of 4 in 47 minutes; AURATE, GOLD and SPX verified.
- EPL: refused by `answer_real_series`, the first such refusal across the kept corpus. A driver-map row read "Arsenal +4.2
  goals vs xG ... (simulation xG table, 140 matches to 31 Oct 2026) | ... | Researched (simulation data)". The xG is the
  season simulator's input, computed from the 140 played matches (`out/club_xg_2627.csv`). The label is loose, but the
  data is observed, not invented. Repair: a sentence where a simulation figure is counted over played matches, games or
  fixtures (within 40 characters, inside one table cell) claims no invented data. "The forecast uses simulated data for
  the missing results" still blocks (test).
- The corpus re-check now passes the round's EPL entry; verdicts added.

Gate: 4,855 passed, 6 skipped; corpus check PASS over 169 missions. AXION SharePoint was not consulted.

## Round 125730: two genuine refusals

- Round 20261213-125730 on 1f1bcf0: 2 of 4 in 54 minutes; EPL and SPX verified. Both refusals are correct; no repair.
- AURATE (`market_probability_traced`): a scenario "Labour market deterioration forces early cuts" was labelled market at
  0.30, citing "implied forwards show cuts priced in". The stored contracts price a February cut at 5.6 % and a March cut
  at 12.4 %. The owner's rule holds: a market label must match a stored price. The corpus re-check also shows an uncited
  cause ("genuine policy regime changes (early 1990s easing, GFC cuts, ...)"). The live loop drops such sentences only
  when it composes a fix, and it stopped on the market label first.
- GOLD (`answer_market_price`): "Kalshi market shows 77% probability of rate >4.25% at Jan 2027 meeting (implying ~23%
  chance of cuts)". With the range at 3.75-4.00 % after the 2026-10-28 decision, "above 4.25 %" prices hikes, so its
  complement is a hold or a cut, not a cut. The check's wording ("an above-rate threshold is not a cut probability")
  names the error.
- Verdicts added. AXION SharePoint was not consulted.

## Round 135155: three of four; AURATE a genuine driver-sizing gap

- Round 20261213-135155 on 3f2accd: 3 of 4 in 58 minutes (EPL 20, GOLD 59, SPX 44 verified).
- AURATE (`driver_transmission`): 2 of 3 driver families have a size traced to a page that prints a figure
  (commodities_energy, monetary_policy). fiscal_policy, geopolitics and sentiment record no figure ("not quantified",
  "none", "OECD index level only"), so they are not sized. This is the same genuine gap as round 095052; the check is
  right to refuse it. No repair.
- Verdicts added. AXION SharePoint was not consulted.

## Round 145042: 4 of 4

- Round 20261213-145042 on 81f02ff: all four done_verified in 50 minutes (AURATE 42, EPL 37, GOLD 49, SPX 48). The two
  refusals from round 125730 (the market label and the threshold read as a cut) did not recur.
- Verdicts added (all clean). AXION SharePoint was not consulted.

## Round 154022: 4 of 4

- Round 20261213-154022 on f7ece19: all four done_verified in 48 minutes (AURATE 43, EPL 16, GOLD 44, SPX 48). AURATE's
  driver-sizing gap from round 135155 did not recur. No refusals, so nothing to repair.
- Verdicts added (all clean). AXION SharePoint was not consulted.

## Holt-Winters and ARIMA as candidates: built, measured, left off (2026-12-13)

Request: a Facebook reel by a statistics page, a six-method explainer (Seasonal Naive, Holt-Winters, ARIMA, Meta's Prophet,
GBDT, sequence NN), asked whether Prophet should integrate "these algorithms". It names no new algorithm. Prophet already has
the seasonal copy (`seasonal_naive`), a global gradient-boosted panel model with conformal bands (`forecast/global_gbm.py`), and
TimesFM for the sequence-model slot. Not built: Meta's Prophet (package-name clash, heavy dependency) and a per-series RNN
(short series; TimesFM covers the slot). Owner decision (AskUserQuestion, 2026-12-13): "ETS + ARIMA, measured first".

Built (`forecast/candidates.py`): `ets_path` (damped additive trend, additive season when two seasons are there), `arima_path`
(ARIMA(1,1,1), or the airline model with a season; orders fixed, not searched), `stat_candidates`, and a switch `STAT_MODELS`
(default False). A fit reads only values before the origin (test). A guard refuses a path that leaves 2x the largest h-step
change in its window: without it ARIMA forecast a change of 10,961,960 points in US unemployment at the origin after the 2020
spike and the combination scored 250x worse; the first table of this measurement was that bug, not a result.

Measured (real public series, rules pool, same settings as forecast_report; weighted interval score of the combination relative
to the rule set, negative is better; coverage of the 80 % band; `scripts/experiments/stat_models_measure.py`):

| Series | 12 steps | 24 steps |
|---|---|---|
| US unemployment (UNRATE) | -0.74 % | +0.43 % |
| US unemployment, not seasonally adjusted | +3.22 % | +10.96 % |
| US consumer prices | -5.34 % | -0.89 % |
| Copper price | -0.57 % | -3.01 % |
| US housing starts | -0.73 % | -0.15 % |
| RBA cash rate | -7.86 % | -2.30 % |
| US federal funds rate | -1.45 % | -4.17 % |
| US 3-month Treasury bill | -3.74 % | -2.83 % |

Policy rates improved in all six cases on the rules pool. The RBA cash rate re-run with its real pool (the market path and the
other candidates, without TimesFM): 12 months -3.22 %, 24 months -0.18 %, 60 months +0.59 %. The gain mostly goes once the
market path is in the pool, and the longest horizon loses.

Decision: not adopted. The bar used for the drift rule (better on every case in a domain) fails on the cash rate's real pool
(+0.59 % at 60 months), and labour_market is mixed. `STAT_MODELS` stays False; nothing in a live forecast changes. Open for a
later decision: policy_rate only, if a measurement with TimesFM in the pool (needs the MLX engine) also clears the bar. This is
not a claimed improvement, and the 15 % bar is untouched. Gate: tests passed, corpus check PASS over 189 missions.
AXION SharePoint was not consulted.

## Round 162851: a year range's tail read as a figure

- Round 20261213-162851 on fdbbc24: 3 of 4 in 54 minutes (AURATE, EPL, SPX verified).
- GOLD stopped on `unverified_figures`: "Bretton Woods fixed-price era (1960–68)" left "68" as a figure the analysis does not
  print. It is the tail of a year range. Repair: the two-digit tail of a year range written with an en or em dash is blanked
  (`grounding._blank_year_span_tail`), applied in `_cleaned` before `_DASHES` turns every dash into a hyphen (a first version in
  `_drop_reference_labels` never saw the dash, and the corpus re-check showed it). A consecutive-year season ("2026–27") still
  goes whole to the season rule (a second version left "2026" behind and test_m9_stale_cells caught it). An ISO month, a
  backwards range, and evidence text (`references=False`) are untouched. The corpus entry now has no unsupported figures.
- The same round left the Holt-Winters / ARIMA measurement finished; see the section above.

Gate: 4,866 passed, 6 skipped; corpus check PASS over 189 missions, round 162851 added. AXION SharePoint was not consulted.

## Round 172324: a negated list item read as a denial; two genuine refusals

- Round 20261213-172324 on 9bf95cc: 2 of 4 in 50 minutes (EPL, SPX verified).
- AURATE (`driver_transmission`): genuine, the third time in this series of rounds (095052, 135155, 172324). Two of three
  families are sized from a cited page (one size, "30", is not in its page's text); the others record "Not quantified in
  source". The check is right. The recurrence says the planner does not find a printed size for every main driver; a
  repair belongs in how the driver research is briefed, not in the check (not started).
- GOLD: `market_probability_traced` is genuine: "Fed holds rates higher for longer" was labelled market at 0.386 while the
  stored Kalshi contract prices "above 4.25 %" at 77.0 % (Jan) and 89.5 % (Mar). The corpus re-check also showed a false
  positive that the live stop did not name first: `answer_scan_consistent` read "(censoring plateau, level shifts, no
  seasonality, outliers, heteroskedasticity, ...)", the ledger's nine entries, as a denial of outliers and missing values.
  Repair: a "no" that follows a comma in a list negates its own item only (`grounding.denied_findings`). "no level shifts,
  outliers or missing values" and "Nothing unusual: no outliers, level shifts or gaps" still deny every item (tests).
- Verdicts added; the corpus check passes. Gate: 4,868 passed, 6 skipped; corpus check PASS over 193 missions. AXION
  SharePoint was not consulted.

## Market labels are checked at the call (owner decision 2026-12-13)

- Measured on the kept corpus since 11 Dec (100 missions: 25 each of AURATE, EPL, GOLD, SPX): 16 partial (AURATE 8, GOLD 5,
  SPX 2, EPL 1). The most common single block is `market_probability_traced` (4: AURATE 2, GOLD 2), a scenario labelled
  'market' whose probability matches no stored contract price, found only at the finish after the forecast and answer
  were built on it. Next: `driver_transmission` (2, AURATE).
- Owner choice (AskUserQuestion): "Earlier nudge, no auto-fix". Built: `prediction_quality.scenario_market_label_refusal`
  runs the finish's own check (`check_market_probability`) on the stored history plus the pending call, and `goal.py` refuses
  a lead's scenario_forecast call before it runs with that check's text, which lists the stored prices this mission read and
  the judgement alternative. A harness call (`plan["auto"]`, its own relabel or re-price) is not refused. Nothing is rewritten:
  a label must still match a stored price, and the judgement caps (0.50 / 0.25 / 0.10, the 0.05-nat budget) are untouched.
  A refused call is not charged. It takes effect from the next round (research_panel is launched fresh).
- To measure next: `market_probability_traced` stops at the finish should fall. If the refusal loops (the same label sent
  again), the stall rule ends the mission as before; that would show as `stalled` with this text.

Gate: 4,872 passed, 6 skipped; corpus check PASS over 197 missions. AXION SharePoint was not consulted.

## Round 181316: 3 of 4; AURATE again on driver research

- Round 20261213-181316 on bf74c13: 3 of 4 (EPL 56, GOLD 66, SPX 58 min verified). AURATE ran 80.7 minutes and ended
  partial on `driver_transmission` and `fundamentals_covered`: only commodities_energy was sized; sentiment, monetary_policy,
  market_pricing and fiscal_policy were not covered.
- Read-only look at the stored mission: 1,354 steps (138 web_fetch, 56 web_research, 9 researcher subagents, 20 driver_map
  record calls; 13 fetches refused as already answered 404 and 11 as the same page three times). The same research tasks were
  delegated twice (RBA statements at steps 776 and 1145, Budget/MYEFO at 910 and 1203, Fed/China at 949 and 1276) and the
  consumer-confidence lane only at step 1353, the last. The recorded findings are almost all one family. AURATE has ended
  partial on driver research in four of the last ten rounds (095052, 135155, 172324, 181316). The checks are right each time;
  the open question is whether lane findings are lost on the way to driver_map or the lanes find no printed size. Not yet
  diagnosed: a read of the lane results against the recorded findings is the next step.
- Verdicts added. AXION SharePoint was not consulted.

## AURATE driver research, diagnosed from the corpus (2026-12-13, read-only)

Lane outcomes of AURATE research sub-agents, from the kept missions:

- Round 181316: 9 lanes, 6 partial, 5 of them with zero findings; 4 ended on "the analysis kept repeating the same step", 2 on
  "finished short of its brief" (no printed figure). Round 095052: 10 lanes, 5 partial with zero findings, the same two reasons.
  Only commodities_energy and a few families reach driver_map with a size, so `driver_transmission` and `fundamentals_covered`
  refuse. The checks are right.
- What the stalled lanes do (steps stored with the lane): the Fiscal lane fetched `budget.gov.au/2026-27/content/bp1/download/bp1.pdf`
  six times in a row. Each fetch returned the same 365 characters ("rendered (JavaScript shell: little text, no table,
  script-heavy)", same sha256); after three the fetch guard refuses ("returned the same page 3 times"), and the lane kept
  asking until the stall rule ended it. The Monetary policy lane did the same with the RBA board minutes index
  (`.../rba-board-minutes/2026/`) and a 404 on `.../2026/dec-02/`. 13 fetches were refused as already 404 and 11 as the same
  page three times in the whole mission.
- So the lane's findings are not lost between the lane and the lead: the lanes found nothing to record, because the primary
  pages they chase are JavaScript shells or 404s, and a lane that insists on the primary page spends its steps on it. The
  lead then delegates the same lane again (RBA statements twice, Budget twice, Fed twice) and the mission runs 80 minutes.
- What would help (not built): treat a page that comes back with very little text and the same hash twice as dead at the
  second fetch (it is today after three), and make that refusal name the way out for figures: a web_research query for the
  figure's own words, the press release instead of the PDF, or search_open_data. Expected effect: one or two fewer wasted steps
  per dead address and a clearer nudge; not measured, and it does not make a missing source exist. The checks stay as they
  are.

AXION SharePoint was not consulted.

## A tiny page that comes back unchanged is dead at the second fetch (owner decision 2026-12-13)

- Owner choice (AskUserQuestion): "Dead-page rule at the 2nd fetch". `tools.refuse_walled_hosts` now records the page length with
  its hash; a page under `EMPTY_PAGE_CHARS` (800) that returns the same hash `EMPTY_PAGE_FETCHES` (2) times is refused on the
  third call, where other unchanged pages still take `SAME_PAGE_FETCHES` (3). The refusal names the characters returned and the way
  out: web_research with the figure's own words, the press release or an HTML page instead of the PDF, or search_open_data.
  A page with no length, or one that changes between fetches, keeps the old rule.
- Evidence: round 20261213-181316 AURATE, the Fiscal lane fetched `budget.gov.au/.../bp1.pdf` six times (same 365 characters,
  a JavaScript shell). Expected effect: a lane gives up a dead address one fetch sooner and is told what to try; it does not
  make an unreadable source readable, and the driver checks are unchanged. Not measured: needs the next AURATE rounds
  (lanes ending "kept repeating the same step" is the figure to watch; 4 of 9 in 181316).
- Gate: the first run failed 13 tests (my guard indexed an unseen address: KeyError); fixed, rerun 4,874 passed, 6 skipped;
  corpus PASS over 201 missions. AXION SharePoint was not consulted.

## Round 193408: 4 of 4 verified

- Round 20261213-193408 on f32d3db (the call-time market label check live): AURATE 52, EPL 23, GOLD 43, SPX 46 minutes, all
  done_verified. AURATE, which ended partial on driver research in 4 of the 10 rounds before, ran 52 minutes instead of 81.
- The new market-label refusal did not fire in this round (0 refusals across 24 scenario_forecast calls: AURATE 13, GOLD 7,
  SPX 4), so it is untested live; the leads' labels matched or were judgement. One 4-of-4 round is not evidence that either
  change helped. The dead-page rule (953fe3a) applies from the next round. Watch: `market_probability_traced` stops, lanes ending
  "kept repeating the same step", AURATE minutes.
- Verdicts added. AXION SharePoint was not consulted.

## Round 202632: 4 of 4 verified (second in a row)

- Round 20261213-202632 on 953fe3a (dead-page rule live): AURATE 49, EPL 35, GOLD 51, SPX 46 minutes, all done_verified.
- Counted in the stored tool errors: the empty-shell refusal fired twice (AURATE 1, EPL 1); the old same-page refusal 8 times
  (AURATE 6, EPL 1, SPX 1); the market-label refusal 0. AURATE lanes: 6, of which 2 still ended "kept repeating the same step"
  (EPL 1 of 7). So the rule fires and the lanes still stall on other pages; two clean rounds are not a measurement of it.
- Verdicts added. AXION SharePoint was not consulted.

## Round 211718: 4 of 4 verified (third in a row)

- Round 20261213-211718 on 4e40ebc: AURATE 37, EPL 28, GOLD 41, SPX 38 minutes, all done_verified; the round took 41.5 minutes (58th shortest of 240 four-topic rounds; not a record),
  No change was made for this round. Three clean rounds after the market-label
  check and the dead-page rule are consistent with them helping, but a sample of three rounds does not separate them from
  chance (the 10 rounds before had 4 AURATE partials); keep watching. AXION SharePoint was not consulted.

## Round 215911: 3 of 4; EPL partial on two genuine gaps (no code change)

- Round 20261213-215911 on a77df51: AURATE 36, GOLD 41, SPX 52 minutes verified; EPL ran 65 minutes and ended partial
  (`not_settled`, 1,017 steps, two auto-continues).
- EPL gap 1 (the stored stop reason): the answer's observed table was computed at 140 played matches (14 each,
  Manchester City 27 points) from football-data.co.uk `2627/E0.csv`; the live file had 144 played matches by the finish
  (City 28 after 15, Liverpool 26 after 15) because Sunday fixtures were played during the 65-minute run. The check was right
  to refuse a table that no longer matched the source. The mission could not restate in two auto-continues. A data source that
  moves during a mission is real; not changed here (restating from the newer file is the lead's job, and the check says so).
- EPL gap 2 (found on the corpus re-check, `league_backtest_stated`): the answer states "MAE 5.2 pts, RMSE 6.8 pts after
  matchday 12", while the league_backtest result printed 6.30 for history_market at matchday 12 (7.09 at 8; 4.63 at the
  last cut). The quoted 5.2 matches none of them. The check refuses it correctly; the figure did not come from the tool.
- Counting: league_backtest_stated has blocked 3 earlier EPL missions (all 6 Dec) and now this one. Not recurring enough to
  act on; verdicts added. AXION SharePoint was not consulted.

## Round 230417: 4 of 4 verified (EPL 100 minutes, the longest of the week)

- Round 20261213-230417 on a3a0b09: AURATE 44, EPL 100, GOLD 41, SPX 66 minutes, all done_verified.
- Counted in the stored steps: the market-label refusal 0 again; AURATE had no stalled lane. EPL ran 2,101 steps and 27 lane
  calls; "Multi-season strength" ended partial ("kept repeating the same step") twice, the other lanes met, and the lead still
  verified. The length is the lane count, not a failed check: nothing blocked, so no change was made.
- Watch: EPL lane count and minutes (this round 27 lanes, 100 minutes) and whether "Multi-season strength" keeps stalling.
  Verdicts added. AXION SharePoint was not consulted.

## Round 004445: 2 of 4; SPX stalled on a guessed file layout, EPL lost its report to a table cell (fixed)

- Round 20261214-004445 on 4bc72ce: AURATE 35 and GOLD 62 minutes verified; EPL (59) and SPX (39) ended partial.
- SPX (`stalled`, sandbox_python at step 22): the lead's cell read `series_prepared.json` and `scan.json` with guessed keys
  (`values`, `dates`, `findings`); the files use other keys, so the lists were empty and `[...][-1]` raised IndexError. The
  same cell was then sent four more times; each was answered with the earlier error, and the stall rule and its two pivots
  ended the run before AUTO_REPEAT (five identical failures, hand-off to a fresh analyst) could be reached. The same
  IndexError shape appeared in 5 SPX missions of 225; four recovered. Not changed: one partial, and the fix (hand-off at
  the third repeat) would change the stall ladder. Watch.
- EPL (`stalled`, driver_map at step 40) also lost its report: `report_document` raised reportlab `LayoutError`, "tallest
  cell 1458.6 points, too large on page 15". A table cell with thousands of characters cannot split across pages. Seen in 3
  EPL missions (20261212-212535, 20261213-145042, this one). Fixed in `artifacts/document.py`: `_fit_cell` cuts a cell that
  would wrap past 40 lines for its column width, with an ellipsis. Test:
  `test_a_table_cell_taller_than_a_page_is_cut_not_a_failed_build` (failed before, passes now).
- Gate: 4,875 passed, 6 skipped; corpus PASS over 221 missions. Takes effect from the next round. Verdicts added.
  AXION SharePoint was not consulted.

## Round 014731: 3 of 4; EPL partial on two driver families the lead did not record (no code change)

- Round 20261214-014731 on 8c60b66 (before the report-table fix): AURATE 48, GOLD 44, SPX 63 minutes verified; EPL ran 48
  minutes and ended `partial_unverified`.
- EPL: the finish was refused with "driver families with no traced research: management; regulation_finance". Both research
  lanes (Management; Regulation Finance, plus three more) ended met, so the research was done; the lead recorded one
  `driver_map` call at step 26 that did not carry those two families, and its finish was then refused five times. The
  strict gate worked as designed. Seen in 2 of 225 missions (this one and AURATE 20261213-181316), so not acted on.
- The next round runs on b2c1daa (report-table fix). Verdicts added. AXION SharePoint was not consulted.

## Round 025037: 4 of 4 verified (first round on the report-table fix)

- Round 20261214-025037 on b2c1daa: AURATE 37, EPL 41, GOLD 46, SPX 39 minutes, all done_verified; round 45.8 minutes.
- All four built their report (one `report_document` step each, no LayoutError). One round does not show the cell cut was
  needed (the cell that failed before may not have occurred here); it shows the cut did not break a report. Keep counting
  LayoutError in EPL. Verdicts added. AXION SharePoint was not consulted.

## Round 033632: 3 of 4; AURATE partial on driver sizes (no code change)

- Round 20261214-033632 on 506d576: EPL 32, GOLD 34, SPX 39 minutes verified; AURATE ran 51 minutes and ended
  `partial_unverified` (18 lead calls, 197 delegated calls).
- AURATE: 2 of 3 driver families have a sized and timed push traced to their cited page (commodities_energy for inflation
  path, inflation); the others' magnitudes read "Not quantified in source" / "No quantified estimate found ... per unit of
  GPR", so the strict size check refused them. This is the same family of stop as round 181316 (research pages that carry
  no figure), not a stall. The open item "driver-sizing briefing for AURATE" is the lever; it needs the owner's decision.
- Verdicts added. AXION SharePoint was not consulted.

## Rounds 042728 to 080614 and the AURATE decision (owner: "Brief lanes to find a sized page")

- Five rounds ran while the AURATE question was open: 042728 (EPL, SPX partial), 051810 4 of 4, 060629 (SPX partial),
  072113 4 of 4, 080614 4 of 4 (EPL 11.8 minutes). AURATE has been verified in the six rounds after 033632 (28 to 36 minutes).
- AURATE sizing: the sizing researcher already fires (`auto: sizing` in 033632, 135155, 172324) and still ended partial when
  the pages print no figure; policy_rate families without a size search (sentiment, fiscal_policy, activity, market_pricing,
  financial_conditions, external_trade) get none. With six clean rounds since, I did not change the briefing text: the
  owner's choice stands as the next change if AURATE partials return; nothing in this batch touches it.
- SPX 042728 and 004445 (same stop): `json.load(...).get('values', [])[-1]` on a series file returned an empty list and
  raised IndexError, so the existing KeyError hint (`SERIES_SHAPE_HINT`) never fired; the cell was re-sent until the stall
  rule ended the mission. `_error_hint` now fires on an IndexError whose traceback line reads `.get('values'|'dates'|'series')`.
  Tests: `test_an_empty_get_values_index_error_gets_the_series_shape_hint`, `test_an_unrelated_index_error_gets_no_series_hint`.
- EPL 042728 (`league_claims_match_fit`): the answer said "xG weight: set to 0 because neither history file carries
  HxG/AxG", which is the signal being left out; "weight" read as use, and "neither" and "set to 0" did not negate it.
  Both now do (`_NOT`). Tests: the sentence passes, "The ratings use xG weighted with results" still blocks. The corpus
  expectation for 20261214-042728/EPL moved from blocked to clear (intended, `--update`).
- SPX 060629 (stalled on `scenario_forecast`), no change: the caps worked (step 214 was accepted at base 0.784), then the lead
  relabelled "recession by end of 2027" as a market price (53%, true to the stored price) and the base-case-over-50% rule
  refused it, with the instruction to put it in the base; it re-sent the refused call until the stall rule ended the mission
  although an accepted scenario_forecast already existed. Two correct rules colliding; noted for the owner, not changed.
- Gate: 4,879 passed, 6 skipped; corpus PASS over 257 missions after the update. AXION SharePoint was not consulted.

## Round 085510: 4 of 4 verified (last round before the series hint and xG-negation repairs)

- Round 20261214-085510 on 6c6683b: AURATE 44, EPL 37, GOLD 48, SPX 58 minutes, all done_verified; round 57.7 minutes.
  AURATE is verified in seven rounds in a row since 033632. No change. The next round is the first on 32294ab.
  Verdicts added. AXION SharePoint was not consulted.

## Round 095259: 3 of 4; AURATE partial on driver sizes again (owner's sizing brief now built)

- Round 20261214-095259 on 32294ab: EPL 14, GOLD 27, SPX 36 minutes verified; AURATE ended `partial_unverified` after 31
  minutes on `driver_transmission`: 1 of 3 families sized (commodities_energy); geopolitics and sentiment "not quantified";
  one figure ("4, 1.9") not found in the cited EIA page. Third such AURATE partial in nine rounds (172324, 181316 before;
  033632), after seven clean rounds.
- The sizing researcher fired (5 "Driver sizes for" briefs in the stored steps) and still found no printed size. Reading its
  brief: the policy_rate geopolitics search used the goal's own words ("Find Australia's official interest rate (the Reserve
  Bank of Australia cash rate response to geopolitical risk index increase estimate") and five policy_rate families
  (sentiment, fiscal_policy, activity, financial_conditions) had no size search at all.
- Change, as the owner chose ("Brief lanes to find a sized page"): `SIZE_QUERIES_BY_DOMAIN["policy_rate"]` with searches that
  name the place and the policy rate for geopolitics, sentiment, fiscal policy, activity and financial conditions;
  `size_queries(domain)` used by `size_brief` and by the sizing step in goal.py; the brief now says a central bank research
  paper, working paper or IMF or BIS note prints sizes (a news article or speech rarely does) and gives each family at most
  two pages before it is reported not sized. The strict size check is unchanged. Tests: two in test_r20261213_partials.py.
- Gate: 4,881 passed, 6 skipped; corpus PASS (257 missions). Takes effect from the next round. Count AURATE partials over the
  next ten rounds. Verdicts added. AXION SharePoint was not consulted.

## Round 102855: 4 of 4 verified (on 722137f, before the policy_rate size searches)

- Round 20261214-102855 on 722137f: AURATE 34, EPL 14, GOLD 38, SPX 31 minutes, all done_verified; round 37.9 minutes (6th shortest of 130 rounds since 8 Dec; the
  shortest was 32.1). No change. The next round is the first on 7f522b6 (policy_rate size searches). Verdicts added.
  AXION SharePoint was not consulted.

## Round 110653: 3 of 4; EPL stalled on a standings table used as match results (no code change)

- Round 20261214-110653 on 7f522b6 (first round with the policy_rate size searches): AURATE 47, GOLD 28, SPX 28 minutes
  verified; EPL ended partial after 46 minutes (`stalled`, sandbox_python at step 27, "Type: <class 'pandas.DataFrame'>").
- AURATE verified, but the stored steps hold no "Driver sizes for" brief, so the sizing researcher did not fire and this
  round says nothing about the new searches yet (no unsized family triggered it). Keep counting AURATE partials and the
  briefs over the next ten rounds.
- EPL: the lead passed `in/current_standings_2026_27.csv` (Team, P, W, D, L, GF, GA, GD, Pts, Pos: a table, not matches) as
  `results` to simulate_season, which needs one row per match with home and away. Seven refusals followed, each naming a
  different slip (an unknown `name` argument, missing home and away columns, a file that was never written, fixtures not one of
  the mission's files, an adjustment without a team, a shift outside -0.5 to 0.5), and between them three identical cells
  that printed the same DataFrame summary; the stall rule ended the run before a season was simulated. The refusals were
  accurate and each cost no call. One mission in about ten EPL rounds; not changed. Verdicts added.
  AXION SharePoint was not consulted.

## Round 115401: 4 of 4 verified (first AURATE round with the policy_rate size searches)

- Round 20261214-115401 on 200cbae: AURATE 52, EPL 46, GOLD 62, SPX 40 minutes, all done_verified; round 61.7 minutes.
- AURATE verified, but its stored steps hold no "Driver sizes for" brief and no "at most two pages" text, so the sizing
  researcher did not fire and this round does not test the new policy_rate searches. (An earlier draft of this entry said
  the briefs were counted above; the count was 0.) One round is not a measurement; keep counting AURATE partials and
  sizing briefs over the next nine rounds. Verdicts added.
  AXION SharePoint was not consulted.

## Round 125551: 3 of 4; GOLD partial on a model probability the recession model never gave (no code change)

- Round 20261214-125551 on 02f20e3: AURATE 31, EPL 19, SPX 37 minutes verified; GOLD ended partial after 47 minutes.
- GOLD: the finish was refused by `model_probability_traced`: "Fed cuts aggressively in 2027" was labelled 'model' at 0.25 in
  scenario_forecast step 205, 208, 211 and 214, with no recession_probability call behind it. Later (steps 364 and 367) the
  lead re-ran that scenario at 0.114 from recession_probability, but the answer still printed 0.25. So the answer was stale
  against its own last scenario call. The finish check caught it correctly.
- Gap, not changed: the 0.25 'model' scenario was accepted at call time (step 214 returned no error). The call-time judgement
  caps and the 0.05-nat budget refused the other scenarios, but nothing at call time refuses a 'model' probability that no
  recession_probability result carries; only the finish check does. Adding a call-time refusal would be a new gate, so it
  is for the owner to decide (same kind of choice as the market-label refusal, which was put to you).
- The sizing brief fired five times here, four with the two-page rule. GOLD is precious_metal, so this confirms the shared
  wording is live, not the policy_rate searches. AURATE, EPL and SPX had no sizing brief this round (checked in their
  stored steps), so the policy_rate searches are still untested. AURATE verified in 31 minutes.
- Verdicts added. AXION SharePoint was not consulted.

## Round 134248: 4 of 4 verified; first AURATE round with policy_rate size briefs

- Round 20261214-134248 on df5225b: AURATE 69, EPL 16, GOLD 40, SPX 26 minutes, all done_verified; round 69.3 minutes.
- AURATE had five "Driver sizes for" briefs, three with the two-page wording ("at most two pages"). This is the first AURATE
  mission to run the policy_rate size searches. EPL, GOLD and SPX had none.
- The size searches did not yield a sized page for every family. The stored steps show searches returning mostly Wikipedia
  and unrelated pages, and at least one brief ended "not sized" (no RBA/BIS/IMF paper printing an output-gap coefficient for
  the cash rate). The count of families that did get a sized page was not checked. One round is not a measurement; keep
  counting AURATE partials and sizing outcomes over the next rounds.
- Verdicts added (4) with `corpus_check --add-new`. AXION SharePoint was not consulted.

## Decisions 2026-12-14 (owner, AskUserQuestion): the three open partials from rounds 125551, 060629 and 110653

- GOLD 125551, call-time 'model' probability: chosen "Add call-time refusal". `scenario_model_label_refusal` in
  `prediction_quality.py` runs the same `check_model_probability` on the stored history when a scenario_forecast call is made,
  so a 'model' probability with no usable recession_probability result of this mission (or a different figure) is refused
  before it runs. Wired after the market-label refusal in `goal.py`, for the lead's calls only (harness calls are exempt, as
  for the market check). The finish check is unchanged.
- SPX 060629, base-case-over-50% rule: chosen "Keep the rule; lead re-labels". The rule (`MAX_SCENARIO_TOTAL` 0.95 and the
  BASE_FLOOR of 0.50 in `forecast/scenarios.py`) is unchanged. The stall came from re-sending the same refused call with
  nothing run in between. `_refused_unchanged` in `goal.py` detects that, and the refusal then says the call was just refused
  and to change the probability or shift, or drop the scenario.
- EPL 110653, standings table as results: chosen "Refuse at call time". `read_matches_csv` in `forecast/sports.py` now names a
  standings-shaped CSV (a team column with two or more totals such as points, played or goals) as a standings table, not as
  match results, and says which file to give instead. A plain CSV with no totals keeps the old message.
- Tests: `tests/prophet_agent/test_r20261214_partials.py` (9 tests). The recession-probability tests still pass (21 in both).
- Gate: `scripts/check.sh` run in the background; result recorded in the next entry.
- Gate result: `scripts/check.sh` passed: 4891 passed, 6 skipped (8 minutes); corpus check PASS on 285 missions (0 kept but
  not reviewed). AXION SharePoint was not consulted.

## Open items 2026-12-14: C3 sign advisory added; D5 and B4 decided by the owner (AskUserQuestion)

- C3 (scenario sign, open in GAP_ANALYSIS_20261211): `check_scenario_sign_consistent` in `prediction_quality.py`, severity
  warn, registered beside the label check. It reads only explicit market-direction words (bearish, bullish, headwind, tailwind,
  negative for, positive for), skips negated and mixed wording and zero shifts, and flags a shift that runs against its own
  evidence's direction. Measured on 285 stored missions: 4,045 scenarios, 17 with any such word, none against their shift
  sign, so no false flags and little coverage. Size is still not checked. Tests in `test_r20261214_partials.py` (14 in that file).
- D5 (research order): owner chose "Keep approved order". No change; first backtest latency stays as measured.
- B4 (forecast-side meeting table): owner chose "Leave it; market block covers it". No change.
- Still open or watch-only: A6 and C5 (not reproduced in round 174751; watch), C4 (triaged, no change), B2 (reported in each
  answer; the 15 % bar is not met and is not moved), D8, G2 and the other chat and roadmap items in GAP_ANALYSIS_20261211.
  E7 and B6 were marked done in that file and are not open. AXION SharePoint was not consulted.
- Round 20261214-145214 on 317e072: 4 of 4 verified (AURATE 20, EPL 22, GOLD 27, SPX 37 minutes); verdicts added.
- D8 (chat, whole-notebook polling), partly fixed on the client: `useNotebook` skips the re-render when the notebook is unchanged
  and backs off from 2 s to 8 s while nothing changes (`web/src/lib/pollDelay.ts`; `web/tests/poll-delay.test.ts`, 3 tests;
  `tsc --noEmit`, the other web tests and `vite build` pass). The API still returns the whole notebook, so a cursor is the next
  step; the client's `cache: no-store` blocks ETag revalidation. Not browser-verified. AXION SharePoint was not consulted.
- D8, completed for transfer and re-render: `GET /api/notebooks/{id}` returns a `version` digest of its body; with `since`
  it answers `{"unchanged": true, "version"}` while nothing changed (`api/app.py`, `tests/prophet_agent/test_notebook_version.py`,
  3 tests). The client (`web/src/lib/api.ts`, `useNotebook.ts`) sends its version and keeps the backoff from `pollDelay.ts`. The
  database reads per poll are the same: a change feed would need a `touch` wherever a source or turn changes. `tsc`, the four
  web test files and `vite build` pass. Not browser-verified. AXION SharePoint was not consulted.
- Roadmap item 21, notebook standing instructions: the API already stored them and gave them to the analyst on every question
  (`notebooks.py` context); the web app had no editor. Added `InstructionsPanel` in the notebook view, saved through the
  existing PATCH. Checked in the browser on the dev server (dev home, a test notebook): typed, saved, the status line read
  "Saved", the text survived a reload. Tests: `test_notebook_version.py` (4 tests, including the round trip and the analyst
  context). Not built: planner-side memory switch (the roadmap's "notebook-scoped memory"). AXION SharePoint was not consulted.
- Roadmap item 6, usage threshold warning: the popover's window rows say "Nearly used up" from 80 % (`WARN_AT_PCT`, chosen as
  the common first warning; not owner-set) and "Budget used up" at the cap (`usageNote` in `web/src/lib/usage.ts`, 2 tests in
  `web/tests/usage-note.test.ts`). The pause-at-cap and "raise budget?" question in the same roadmap item are not built.
  Web-only batch: `tsc`, the web tests and `vite build` pass; not browser-verified. AXION SharePoint was not consulted.
- Roadmap item 2, notifications for runs not on screen (part): the needs-you list now announces a run that starts to need the
  person (a question, a pause at a checkpoint or budget stop) when that run is not open on screen. The first check only records
  what is already waiting. Logic in `web/src/lib/needsNotice.ts` (4 tests in `web/tests/needs-notice.test.ts`); `NeedsYou` passes
  the open ids from `Sidebar`. Not done: finished and failed runs that are not on screen, and "could not start". Web-only batch:
  `tsc`, the web tests and `vite build` pass; not browser-verified. AXION SharePoint was not consulted.
- Roadmap item 2, finished part (owner choice, AskUserQuestion): a run that was working and then completed, partial, failed or
  outcome_unknown is announced when it is not open on screen. `useFinishNotices` checks the forecast and notebook lists every
  15 s and sends only the notice (no re-render); the first check only records. Logic in `web/src/lib/finishNotice.ts`
  (5 tests in `web/tests/finish-notice.test.ts`). A run that starts and finishes between two checks is missed; a
  could-not-start notice is not built. Web-only batch: `tsc`, the web tests and `vite build` pass; not browser-verified.
  AXION SharePoint was not consulted.
- Roadmap item 8, passage citations: scoped in `docs/prophet/PASSAGE_CITATIONS_SCOPE.md`. Owner chose paragraphs and to keep page
  text. Phase 1 (page passages) built: each passage carries a span, the page sha256 prefix and the exact character range
  (`with_spans`, `research/passages.py`; 6 tests in `tests/prophet_agent/test_passage_spans.py`). Table row ranges are not built;
  Phases 2 and 3 (citations checked against spans, and reader links) need their own approval. AXION SharePoint was not consulted.
- Panel round 20261214-152906 (sha 4fcacb0, 49.5 min): AURATE, EPL, GOLD and SPX all `met`, with no blocking or unsupported checks
  in the corpus. Verdicts recorded with `corpus_check --add-new`; the corpus test passes (17). Nothing in this round needs a fix.
- Roadmap item 8, Phase 1 remainder (tables): each table listed by `web_fetch` and `find_in_page` carries a span naming the page
  hash, the locator and the row range 0 to row_count (`_table_view` in `tools/research_tools.py`). Per table, not per row; row-level
  spans for landed series are not built. Tests: `tests/prophet_agent/test_passage_spans.py` (+3), and the pinned table test in
  `tests/prophet_agent/research/test_find_in_page.py` now checks the span. Loop journal: `.goal-loop/journal-passage-table-spans.jsonl`.
- Roadmap item 8, Phase 2 (advisory, owner approved to start 2026-12-14): `check_citation_spans` (warn) reads span tokens in the newest
  scenario_forecast evidence and requires each to appear in a successful tool result of the mission. The web_fetch, find_in_page
  and web_research tool descriptions now ask for spans in evidence. Tests: `tests/prophet_agent/test_citation_span_check.py` (6).
  Not yet measured by a panel round. Loop journal: `.goal-loop/journal-passage-phase2.jsonl`. AXION SharePoint was not consulted.
- Roadmap item 8, Phase 3 groundwork: `resolve_span` (research/fetch.py) and `GET /api/research/span` return the exact stored text
  a passage span names, read-only with no network; table spans return locator and rows. Refused for no page, an ambiguous hash, a
  failed page or a range outside the text. Tests: `tests/prophet_agent/test_span_resolver.py` (8). The console reader waits for
  spans in answers (Phase 2 measurement). Loop journal: `.goal-loop/journal-passage-phase3.jsonl`. AXION SharePoint was not consulted.
- Roadmap item 8, Phase 3 (built 2026-12-14 at the owner's request): answers render each citation span as a chip that opens the
  stored passage (or a table's locator and rows, or the reason it cannot be checked). Web tests: `web/tests/span-tokens.test.ts` (8);
  tsc and vite build pass. The chip is not yet seen in a real answer: no measured answer carries a span. The sanitiser encodes
  table brackets, which the chip now decodes. Loop journal: `.goal-loop/journal-passage-phase3.jsonl`. AXION SharePoint was not consulted.
- Roadmap item 8, row spans: a landed CSV carries `<sha12>:data:0-<rows>` (`_result` in `tools/opendata_tools.py`); the citation check
  accepts it when a landing call printed it, and the resolver refuses it as a file span, not a page. Per-value row spans not built.
- P8 and P9 (gap analysis): not a code fault. FreeRouter is tried last in fallback mode, so a spent budget falls through to the
  default backends; the RBA miss comes from what they return. Closing it needs a retrieval evaluation with a labelled question set,
  which is for the owner to decide. Loop journal: `.goal-loop/journal-rows-and-search.jsonl`. AXION SharePoint was not consulted.
- Roadmap item 8, per-row spans: each row a landed CSV result prints has a span `<sha12>:row[i]`, and the last row has
  `last_row_span` (`_result` in `tools/opendata_tools.py`). The citation check accepts a row a landing call printed. Not built: mapping
  a sandbox-computed value to its row. Loop journal: `.goal-loop/journal-row-spans.jsonl`. AXION SharePoint was not consulted.
- Panel round 20261214-172927 (sha c8ff9e0, 45.1 min): AURATE, EPL and GOLD met with nothing blocking. SPX is `met` in the store but its
  corpus verdict carries the blocking check `market_stated`: its market_benchmark read was not stated in the answer. The answer lists VIX
  as left out of the driver table and gives no implied-volatility figure, so the check is right to flag it. Recorded as the corpus
  stores it; not fixed here. This is an open answer-quality finding for the owner to decide on.
- SPX round 20261214-172927 diagnosis (2026-12-14, read-only): the answer does not state the VIX implied volatility the mission read
  (23.25%, CBOE, 2026-12-11), so `market_stated` is right to flag it. The repair (`add_market_sentence`) would add the figure, and the
  check passes after it. But the delivered text does not contain the repair. Run now on the delivery-path checks, the stored text also
  fails `scenario_label_consistent` and `scenario_depth`, which the corpus does not report because it runs on the model's text without
  the appended blocks. The round's record says `done_verified` with no contract failures. Why the live run reported it so is NOT traced.
  Next step: replay the lead's finish path on this mission's stored evidence and find which checks it ran and in what order. Open defect
  candidate: a delivered answer that fails blocking checks while its status is met.
- SPX round 20261214-172927, cause found and repaired (2026-12-14). The answer stated the VIX implied volatility (23.25%) only in a
  driver-table row, "Volatility & flows (VIX)". The draft passed market_stated. Then the result assembly in goal_program ran
  driver_quality.tidy_driver_tables, which drops any driver row whose effect reads "no effect"; it dropped that row, so the figure left
  the text and the sentence "Left out of the driver table ..." was written in its place. Nothing ran the market check after the
  assembly, so the answer was delivered as met while failing market_stated. Reproduced on the stored draft: tidy removes 23.25 and
  market_stated then fails; add_market_sentence restores the figure and the check passes. Repair: the final guard in goal_program
  re-runs add_market_sentence on the returned text straight after tidy. Test: test_tidy_drops_the_table_row_that_stated_the_vix_and_the_final_guard_restores_the_figure.
  Still open: the other blocking checks that the assembly does not re-run (scenario_label_consistent and scenario_depth failed on the
  stored draft's prediction checks too; they are not in the mechanical fixes and were not traced). A general re-check after assembly is
  not built.
- SPX round 20261214-172927, the two scenario warnings traced (2026-12-14). Correction to the entry above: scenario_label_consistent and
  scenario_depth are severity warn (SCENARIO_LABEL_SEVERITY, DEPTH_SEVERITY), so they never blocked delivery. Only market_stated was a
  blocking loss, and it is repaired above. Both warnings are accurate on the stored evidence: "Sticky inflation, higher for longer"
  (0.10, judgement) cites a Kalshi price (77.5%), so it should be labelled market or lose the market wording; "Sticky inflation" and
  "Productivity boom / AI-driven earnings surge" (judgement) state no base rate. These are model-output quality, not a code defect.
  Not changed: promoting either check to blocking is an owner decision, as their severity comments say they wait for a measured run.
