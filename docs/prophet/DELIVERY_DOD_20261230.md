# Delivery loop, 30 December 2026: goal, definition of done, TODO log

Continues the handover in `takeover.md`. The loop journal is `.goal-loop/journal-delivery-20261229.jsonl` (not committed).

## Goal

Bring Prophet to a state that can be handed over: the fallback comparison judged, the known gaps in `takeover.md`
sections B and C closed with evidence or accepted by the owner, and the offline gate green.

## Definition of done

| # | Check | How it is checked |
|---|---|---|
| 1 | Fallback comparison filled (4 goals, 2 runs, 2 models), judged, and written up with its limits | `docs/prophet/FALLBACK_COMPARISON_20261229.md`, judge output under `data/evidence/cmp_20261229/` |
| 2 | Chain order decided by the owner | owner answer recorded below |
| 3 | Order-style process text softened, fact checks kept | tests in `tests/prophet_agent/test_playbook_gates_are_advice*.py` |
| 4 | Audit defects (analytics, TimesFM, UI) fixed or explicitly accepted | a failing-first test per fix |
| 5 | Harder research missions run on the fixed code | a run note with mission ids |
| 6 | Unverified UI changes checked in a browser | screenshots or page text in the run note |
| 7 | `scripts/check.sh` passes on the committed tree | gate output |
| 8 | Committed and pushed to `origin/main` | `git status -sb` |

Out of scope (standing): port 8010, `data/panel_loop/`, launchd `com.prophet.panelloop`, the owner's SharePoint,
deployment, moving the 15 % TimesFM bar, fast mode.

## Owner decisions (30 December 2026)

- Harder research missions: free search first on all of them, then one hard mission repeated with paid search.
- Two old panel missions from 20 December that were waiting on a question: delete them and run the two goals again as
  new missions on free search. Deleted on 30 December (ids `7be2354a…`, `28a89331…`); the rows are gone from the ledger.
- No hosted CI. The gate stays local.
- Responses stay as they are apart from compression; a transformed-scale error gets a note; two values on one date
  need a method.
- Model order: check the 550B again before deciding (it answered again on 30 December). After its eight runs: keep the
  order (550B, then 120B, then GLM).
- A run answers after 90 minutes of working time with a partial answer; the panel loop is exempt.
- A cell's numbers presented as TimesFM's: state TimesFM's returned values to the writer and final check; no block.
- The baseline check blocks only when the backtest says the simple rule is clearly better.

## TODO log

| Item | State |
|---|---|
| Resume after an unfinished Stop ended the mission at once | fixed, `tests/prophet_agent/api/test_resume_after_stop.py` |
| Analytics: partial periods, duplicate dates, mixed percent, dotted thousands | fixed, `sandbox/test_audit_20261230_data_correctness.py`, `sandbox/test_repeated_dates_need_a_method.py` |
| TimesFM: intermittent row label, band status, short series, long horizons | fixed, `tools/test_audit_timesfm_tool_facts.py`, `forecast/test_audit_timesfm_row_label.py` |
| Metrics with missing forecasts, scenario hint scale, small-figure formatting | fixed, `test_audit_20261230_metrics_scenarios_fmt.py` |
| Web console: panel labels, sidebar states, draft progress, empty series, links | fixed, web tests |
| Order-style process text | softened, `test_playbook_gates_are_advice_round2.py` |
| Comparison cells lost to "database is locked" | retry added, `runtime/test_busy_database_is_retried.py`; cells resumed |
| Mission response size | gzip, no field change (owner choice) |
| Fallback comparison, 16 cells, judged and written up | done, `FALLBACK_COMPARISON_20261229.md` |
| Blend answer presented members as producing a shifted centre | fixed, `test_blend_shift_is_stated.py` |
| Own file named as a series origin was refused with no fix, leaving a panel unfinished | fixed, `tools/test_origin_error_states_the_fix.py` |
| Panel band shown as "not recorded" for raw and pooled bands; doubled caption | fixed, `test_panel_series_provenance.py`, web tests |
| Browser checks: home toggle, Stop note, panel series picker, live draft label | passed |
| 550B answers again (30 December); eight runs on the four goals | done, `FALLBACK_COMPARISON_20261229.md` |
| Chain order | kept (owner, after the 550B results) |
| 90-minute answer limit | done, `api/test_answer_at_the_time_limit.py`. The first version missed notebook questions, so the research runs of the evening worked past it; fixed the same day |
| A partial answer named its failed check only as "a required check did not pass" | fixed for every blocking check, `test_every_blocking_check_has_plain_words.py` |
| Three download calls models phrase slightly wrong; writer and final check told which forecast tools completed | done, pushed |
| One notebook delete held the ledger's write lock for minutes: three of five research runs failed and panel rounds returned nothing | fixed, `notebooks/test_delete_does_not_block_the_ledger.py`; a locked run is now resumable; pushed |
| Re-run gold and S&P 500; harder research missions | gold and S&P 500 done on the 120B; macro (`e7c23dce…`) and economic (`522678d5…`) answered partial at 134 to 148 minutes of wall time; micro, political and social failed on the lock and were run again: retail and migration answered partial (142 and 127 minutes); the oil run was stopped by this work at 150 minutes with no answer. All three started before the limit fix |
| A sub-agent's four-month average reported as TimesFM's forecast (AUD/USD run) | fixed by stating TimesFM's values, `test_completed_forecast_tools_are_stated.py` |
| Lower baseline score over two windows made a run partial, and the reader was told no comparison ran | fixed, `test_baseline_gate.py` |
| A delete still spent 22 to 25 seconds searching for run folders a fork uses (the panel loop gives a delete 30) | fixed: a byte search, 22.4 s to 1.2 s with the same 200 ids on the live ledger |
| Real TimesFM 3 tests (`pytest -m timesfm`) after the TimesFM tool changes | 4 passed on 31 December |
| Significance claimed after every test raised inside its cell (AUD/USD run) | the writer and final check are told which calculations reported errors, caught ones first, non-blocking (owner, 31 December), `test_cell_errors_are_stated.py`. This covers that fault only; the other research answer faults below stay |

## Live checks and one disturbance (30 December, night)

- The limit, shortened to 4 minutes on a test server: a notebook question answered partially with `answered_at_limit`
  after 6.3 minutes of working time (the part in progress finishes first).
- The exemption: the four missions of the panel round that started 23:45 carry no time limit.
- Test runs deleted with the owner's approval: 54 notebooks, 3 quick forecasts and one probe notebook.
- Disturbance caused by this work: while the 54 notebooks were being deleted (22:57 to 23:23, with the gate running on
  the same Mac), the panel round stalled. No mission wrote anything for 5.5 minutes from 23:07, their leases lapsed,
  the test server sharing the ledger marked EPL, GOLD and AURATE interrupted, and the round recorded them as timed out.
  The next round started normally. The mechanism is not proven: a delete held the write lock for 1 to 2 seconds when
  replayed on a copy, and the deleted rows cannot be replayed. Delete many notebooks only between panel rounds.

## Research answer faults seen and not fixed

Checked against the run records (a Haiku agent listed them; the first two were confirmed by hand). No current check
catches these: they are claims the model wrote, not numbers the harness can trace.

- AUD/USD: every Granger test raised an error in the sandbox, yet the answer says which signals are "significant".
- Inflation: "cash rate held at 4.35%" beside the Reserve Bank table it cites, which assumes 4.7% for December 2026;
  sources in the run give both 4.35% and 4.85%.
- AUD/USD: iron ore is called the strongest leading signal with no overlapping data for it, and the dollar index is
  called unusable although it has the strongest correlation in the run; seven band values differ by 0.001 to 0.002.
- Inflation: the rent weight, rebate amount and rent growth are not supported by, or contradict, what was fetched.
- Migration: an annual total (about 286,000) is forecast and reported as "people per quarter"; the answer's own text
  gives 44,702 for the June quarter. Marked partial for another reason.
- Retail: no official series could be fetched; the level is a judgement, and the answer says so.
- Inflation with paid search: stalled at 58 minutes re-reading a loaded file, never called the forecast tool, and gave
  Reserve Bank projections with no range. More search did not make a better answer in this one pair.

## Corpus review and research gaps (31 December)

Owner decisions: state the failed calculations (done, 9b91b2a3); a short research pass (`RESEARCH_PASS_20261231.md`);
review a sample of the unreviewed corpus; mark driver rows whose figures are not found; build research gaps 1 to 4.

Sample of 50 unreviewed missions (random, seed 20261231): today's checks block 6, list unsupported figures in 1, pass 43
and find no answer text in 1. Two of the blocks were false alarms. Some passing answers still carry wrong figures (four
missions, confirmed by hand). Haiku agents also reported faults that were false because their evidence files were cut
short, so only the faults reproduced against the stored run are acted on.

| Fix | Test |
|---|---|
| A search score (4.3336) no longer supports a figure (4.33%) as evidence | `test_retrieval_metadata_is_not_evidence.py` |
| A signed interval bound ("-0.060") is no longer read as a Brier score | `test_check_false_alarms_20261231.py` |
| Several risk indices on one line are each checked against their own reading; "GPR acts" is no longer compared with the threats reading because of a later word | `test_check_false_alarms_20261231.py` |
| A fixtures file that lags the results no longer replays scored football matches (same sides within 3 days) | `test_fixtures_not_counted_twice.py` |
| A driver row whose figure its cited source does not print is marked; nothing is blocked | `test_impact_map_unfound_figures.py` |
| Note: a year's total stated as per quarter or month (advice only; 0 hits on 149 other answers) | `test_period_and_link_notes.py` |
| Note: a web address in the answer that no call returned (advice only; 4 hits on 149 answers) | `test_period_and_link_notes.py` |
| Every backtest writes `out/backtest_windows.csv` and the console lists it | `test_backtest_windows_table.py`, `api/test_backtest_table_is_listed.py` |
| Scenario probabilities are logged and can be scored (mean Brier against equal weights) | `test_scenario_track_record.py` |

A second Haiku review of these changes found faults that are fixed and tested: the search-score filter also dropped a
tool's own score; the period note could take seconds on a long run of digits and matched amounts 1% apart (now 0.5%);
the link note flagged an address a source wrote with `&amp;`.

Limits:
- Scenario probabilities are logged only for a mission with a delivered forecast table.
- A wrong figure that happens to appear elsewhere in the run (a borrowing cut of $54bn where an unrelated 54.0% was
  fetched) still passes the figure check in the answer text.
- Scenario outcomes are entered by a person: `python -m prophet_agent.runtime.track_record list`, then
  `resolve <id> "<branch>"`. Nothing resolves them by itself.
- The backtest table is a file beside the answer. The answer text does not quote it.
- The period note reads amounts of 1,000 or more in web sources. Rates and small counts are not checked.
- Not observed on a live mission: the period and link notes, the driver-row mark, the window table in the console.

Effect on the 345 reviewed missions (expectations updated for these only):
- `20261206-064106/EPL` no longer blocks: the flagged "Brier score" was the lower bound of a confidence interval.
- `20261214-181444/GOLD` and `20261214-193315/AURATE` now block on the risk readings. Both give the GPR threats reading
  as the acts reading. Owner decision (31 December): keep the check and waive these two. This is one new block, on a
  wrong reading that used to pass.
- Seven figures in six missions are now listed as unsupported. Each had been matched only by a search score, an offset
  or a span id. Models also write a narrow space before "%", which is now read as a percent.

## Live check of the 31 December changes

One AUD/USD mission on an isolated test server (`data/evidence/live_20261231/`), free search, default time limit.
It finished in 43 minutes and was stored as verified.

Seen working:
- The console's artefact route lists `backtest_windows.csv` for each backtest run.
- Driver rows carry the mark field; no row had an unfound figure, so no mark was shown.
- The period and link notes raised nothing, and the answer had no case for either.
- No scenario was logged: the run made no scenario forecast.

Not seen: a planner marking a value `magnitude_kind: level`.

Faults in the answer, each checked against the run's own records:

| Fault | What the records show |
|---|---|
| Rolling regression quoted as rate gap +0.22, iron ore +0.31, VIX -0.28, DXY -0.38, all significant, 53 % explained | The regression cell printed 0.065, 0.003 (p = 0.50), +0.015, +0.064 and R2 0.32. A sub-agent invented the quoted figures; its own check listed several as unsupported and marked the report partial |
| "Monthly average" forecast and history | Every series was built from month-end values |
| Last value "0.6525 (2026-12-31)" shown as a full month | The data ends 24 December |
| "0.6525 [0.606, 0.729] for each month" | The range is TimesFM's June range; the centre is the flat naive line |
| Windows "from 2010m1" | The first tested month is January 2015 |

The figure check let the invented values through because it accepts a number that appears anywhere in the run
("0.22" matched an error score of 0.2221, "53 %" a data value of 0.5224). Across 1,504 kept missions, 61 answers restate
a figure a sub-agent's check had rejected that no tool printed with those digits; 6 of those were stored as verified
(some of the 61 are false matches such as run identifiers).

Owner decisions on these (31 December): remove the lines with unprinted figures from a sub-agent's report; note
month-end values passed as averages; state the three smaller facts to the writer and final check. Nothing blocks.

| Fix | Test |
|---|---|
| A sub-agent's report loses the lines and findings that state a figure its own tools never printed; the report as written is kept for audit | `test_rejected_figures_left_out.py` |
| Note when the question asks for a period average and the series was built from last values | `test_month_end_and_run_facts.py` |
| The writer and final check are told TimesFM's range for each period, that the last period had not ended, and the dates each backtest tested | `test_month_end_and_run_facts.py` |
| A month labelled with today's date is marked unfinished | `test_month_end_and_run_facts.py` |
| `help()` output that names an exception class is no longer stated as a calculation error (seen on this run) | `test_cell_errors_are_stated.py` |

Limits:
- A sub-agent figure that happens to match a number its own tools printed still passes.
- The date the data really ends is not recorded for a downloaded file, so the statement says the period is unfinished
  without giving it.
- The month-end note reads pandas-style cell code; a series reduced another way is not seen.
- None of these five was observed on a live mission after the change.

### Second live run (31 December, mission 86ea4ccf89ad, 29 minutes, stored as verified)

Same question, on the code with the five fixes. Free search only, isolated server.

Seen working:
- Series were built from monthly averages, so the month-end note stayed silent (its firing was not exercised live).
- Each month has its own range; the tested dates (January 2021 to December 2026) match the backtest records.
- The forecast record marked December as a period that had not ended.
- Sub-agent reports lost figures their tools had not printed, including driver-adjusted forecasts worked out without a
  calculation.

Faults found in the run, checked against its records:

| Fault | What was done |
|---|---|
| The removal also took the backtest scores the lead had written into the sub-agent's task | Fixed (owner: keep task figures). They stay marked as unverified to the lead |
| Line-by-line removal cut three one-paragraph reports from about 3,000 characters to 245 | Fixed (owner: by sentence; table rows whole). Replayed on the saved reports: 1,900 to 3,300 characters kept |
| The accuracy paragraph said "the centre line is no better than the simple rule" when the centre line was a simple rule, and quoted the coverage of a range that was not delivered | Fixed |
| The answer called the range calibrated; the tool said it was not | The writer and final check are now told (owner). Nothing is blocked |
| A household debt ratio of about 180% with no source passed the figure check | Catalogue descriptions no longer count as readings. It still passes, because 180 is also a backtest window number: see the owner's decision below |
| The answer's driver table gives a China PMI of 49.5 (found by one lane) while the code-written table says none was obtained (another lane) | Not fixed: two lanes' records disagree |

Owner decision on matching by value: design a stricter check (a figure must come from the source named for it) and show
its measured effect before anything changes.

None of the second round's fixes has been tried on a live mission.

A review of this round found four faults before the gate, all fixed with tests: a calibrated range would have been
called uncalibrated; "not scored" could appear beside a score; a small number in a task could keep the same number
anywhere in the report; "Dr." split a sentence. Gate on 0070111a: pytest 6744 passed, 6 skipped; web 306 passed; corpus
check passed (345).

### Stricter figure check: measured, not built (31 December)

Read-only, on 249 saved answers sampled at random (seed 7). "Newly flagged" means flagged by the version and not by the
current check. Scripts and lists: `data/evidence/live_20261231/stricter*.py`, `stricter*.json`.

| Version | Answers newly flagged | Figures | Stored verified among them | Judgement |
|---|---|---|---|---|
| A: counters and positions no longer count as readings | 15 | 57 | 11 | Flags real league-table figures ("points" was wrongly treated as a counter); misses the 180% case |
| B: a figure with a unit or decimals must sit near a word its line uses | 43 | 145 | 22 | Mostly real table rows: number lists carry no words |
| C: as B, only percentages and money stated in prose | 52 | 78 | 29 | Catches the 180% case; at least 7 of 12 sampled flags were the run's own forecast figures |

Tool results store most numbers without a label, so a figure cannot be traced to its subject. Owner decision (31
December): keep the current check and record the limit.


## Third live run (31 December, mission 028fccb1f19f, code 0070111a)

Same AUD/USD question, isolated server, free search. Ended partial after 92 minutes, at the 90-minute limit.

| Finding | Evidence from the run record |
| --- | --- |
| No forecast tool ran: no `timesfm_forecast`, `backtest_series` or `forecast_report`. The forecast is a random walk with drift written in a code cell, and the answer does not say TimesFM was not run. | Lead loaded all three tools at its first step and never called them. The lane given `forecast_report` started beside the lanes it depended on and finished short of its brief. |
| The lead asked for sub-agents whose briefs had already run, again and again. | 69 of its 117 decisions were refused lane plans, 40 in a row at the longest, about 9 of 92 minutes. Runs 1 and 2: 3 of 16 and 2 of 20. Lanes stay on offer after refusals by the decision of 28 December (D12). |
| Releases already published are listed as events to come. | "RBA SMP Nov 2026 publication (expected early Nov 2026)" and "Fed SEP Dec 2026 (released 16 Dec 2026)", in an answer written on 31 December. The writer is told the date. |
| "Lowest out-of-sample errors" is not true on every score in the answer's own table. | Error-correction RMSE 0.0223, random walk 0.0225. |
| Sentence trimming kept the reports. It also cut a few process sentences over small numbers. | Lane a2 1,585 to 1,318 characters, a4 1,311 to 1,014. Cut over "10, 1m, 3m, 6m" and "3, 1, 2". |

Not exercised by this run, because no forecast tool ran: the range and calibration statement, the accuracy paragraph, the
month-end note, the magnitude level and the driver-row mark.

Owner decisions on these (31 December), and what was built:

| Fault | Decision | Change | Test |
| --- | --- | --- | --- |
| No TimesFM, answer silent | Say it in the answer | A fixed line is appended to a forecast answer when no forecaster ran; it names the run's own code only when a code cell ran. Read over the three saved runs, it appears on the third alone. | `test_no_timesfm_is_stated.py` |
| Refused lane plans repeated | Pause them one step | After three refused requests in a row the next decision is not offered lanes or delegate. | `test_refused_lanes_pause.py` |

Not built: the line is not written when only a backtest ran and the delivered figures came from code, because TimesFM did run.
Listing already-published releases as upcoming, and a lane starting beside the lanes it depends on, stay open.
The line also stays silent after a season simulation, whose figures come from its own labelled block, and after a driver scan,
even one that scored nothing: saying nothing is preferred to a line that could be false.

31 December: the owner accepted the open items (takeover.md section B) as known gaps and closed this round of work.

## Gap work after the close (31 December)

The owner asked to go further into the accepted gaps. Each was measured on saved runs first; the owner chose all four
fixes, proven by tests and saved runs, with no live run.

| Gap | Measured | Change | Test |
| --- | --- | --- | --- |
| A running month labelled by its first day is not marked | 54 saved runs had an unflagged current-month label; how many were unfinished is not known | `build_series` and `prepare_series` record how far the last period got; the forecast record marks it while the period runs | `test_open_period_is_marked.py` |
| A lane starts beside the lanes it depends on | 331 of 10,786 lane reports say another's work was missing (138 of 807 runs; regex count, 8 hand-checked) | Stated to lanes and to the planner; order not enforced | `test_started_together_and_past_dates.py` |
| A past release listed as upcoming | About 5 real cases in 1,511 answers; the best rule was right on 5 of 14 flags | One line for the answer writer (composer.v16) | same file |
| Nothing said what held the ledger on 30 December | The round's records were deleted by the loop's own clean-up | A write waiting or holding 30 s or more is logged with file, line and function | `test_slow_ledger_writes_are_logged.py` |

Checking the two marks never seen live (scripted mission, offline) showed both wordings in the console, and found the
answer's own driver table printing an unfound size with no mark. The table now marks it. On saved runs, 29% of rows that
state a size are marked (305 of 1,038 over 66 missions); about 98 in 100 of the marked figures appear elsewhere in the
run. Owner decision: word the two apart, "not in the cited source" and "not found in this run", in the answer table, the
console and the driver map file (`test_answer_driver_table_marks_unfound_sizes.py`, `impact-map.test.ts`).

Limits: the slow-write log covers the main ledger writer only, and for another process's lock it can only say so; that
process logs itself when its write ends. A series whose pandas attributes are lost before saving is not marked.

## Partial panel runs (31 December)

Measured on the kept panel rounds, then fixed. Owner decisions: build all four, after seeing the reasons.

**Why runs ended partial**
- Repeat-step stalls: about 70 to 83% of runs on each day from 24 to 29 December (served by the 120B), 36% on 30
  December and 12% on 31 December (550B). The timing fits the model change; it is not proof.
- On 30 and 31 December the main other cause was the final evaluator: 23 of 27 non-stall partials.
- All 23 answers were rewritten after the evaluator judged a draft, and the rewrite was not judged, so the stated gap
  described the draft. A haiku agent read the 23: the named fault was in the delivered answer in 7, not in 12, unclear in
  4. One "not" was checked by hand. 15 of the 23 quoted 8 or more consecutive words of the evaluator's reason.

| Change | Test |
|---|---|
| The answer written after five refused finishes is judged once more; verified only when that verdict and the finished-answer checks pass, otherwise the reason names what was found in this text | `test_rewritten_answer_is_judged.py` |
| The writer is told not to quote the review, and quoted complaints are removed by code (13 of the 23 saved answers) | same file |
| Sums the checker recomputed differently go to the lead's writer, not only to the judge; checker.v4 also asks for bounds, blends and average changes | `test_writer_is_told_of_wrong_sums.py` |
| A repeated step is named with what it gave; a Python file-not-found error is stated with how a file reaches a run | `test_repeated_call_is_named.py` |
| A driver record's reply names figures its cited source does not print | `test_driver_record_says_what_sources_lack.py` |
| The driver-row mark reads each source once: the table took up to 87 s on a large run, 4.7 s after | `test_driver_marks_read_each_source_once.py` |

A haiku review before each commit found faults that were fixed first: a judged figure in one row excusing another; a
sub-agent's sums reaching the lead; the clean-up deleting content that shared the review's words; ordinary output read as
a missing file.

Limits: a wrong blend or bound with no sum in the answer is not caught; a complaint worded unlike a review ("The draft
rests on ...") stays; the extra verdict costs one evaluator and one checker call on each such run.

Gate: 6,810 passed, web 307/0, corpus PASS 345. Commits 6f70d76f and 2e6c1bf7.

### Live run after these fixes (mission 7ce868f1, AUD/USD, code 6f70d76f plus the citation note)

Ran to the 90-minute limit and ended partial. It exercised little of the day's work: no driver map, no unfinished month,
no repeated-step note, no slow ledger write, and the refused-finish rewrite was not reached. It showed two other faults:

- The headline "80% prediction interval of [0.6579, 0.6979]" is a flat 0.02 either side that a sub-agent typed into a
  code cell (`band = 0.02`). The cell printed it, so the figure check passed it.
- An answer written at the time limit gets no figure removal, claim checks or second verdict, and its stated gap
  describes the draft. On this answer the checks, run afterwards, would have changed nothing.

### The two faults the live run showed (owner, 31 December; 0d20370e)

| Owner choice | Change |
| --- | --- |
| Same checks for time-limit answers | Unprinted figures rewritten out, claims checked, quoted review removed, final text judged once. The answer stays partial (the 90-minute choice); if it passes, the reason says it was written before the run finished. |
| Note under a typed range | `untooled_ranges`: a stated prediction, forecast or confidence range that no forecast, backtest, scenario or market tool returned is named under the answer. Never blocks. |

A Haiku review of the first version found five faults, fixed test first: a time budget ending during the checks lost the
written answer; ranges in millions, thousands or percentages were noted wrongly; an oversized number in a result raised.
It also flagged that an early answer could show as verified, which was reversed.

Evidence: gate 6,832 passed and 6 skipped, web 307/0, corpus PASS 345. The note fires on the live run's typed band and on
42 of 422 saved answers since 24 December. No live run of this change.

### Short live run of these checks (mission 99c6fcca, AUD/USD, code 3388a7c3, limit cut to 10 minutes)

The limit and the 30-minute part length were both cut to 600 s, in the test server's own copy of the code only. At the
limit the answer was composed, rewritten without unprinted figures, claim-checked and judged, and stayed partial with the
judge's reason. The "TimesFM was not run" line and the range note appeared. Faults found:

- The answer's backtest (MAE, RMSE, directional accuracy, 72% coverage) was written by the model; no cell had printed any
  error score. The console does not show the result's list of unprinted figures. Owner: name them under the answer.
- The range note also named the centre range of the same sentence. Fixed.
- The "TimesFM was not run" line said the figures came from the run's own code. Reworded to "code or the model's judgement".

All three are in 2a43be51: gate 6,837 passed and 6 skipped, web 307/0, corpus PASS 345. The figures note would appear on
90 of 426 saved answers since 24 December. It has not run live.

## Panel round 20261231-221815 (code b6f7f1de, read on 1 January)

AURATE and SPX verified; EPL and GOLD partial.

- **GOLD** was ended as stalled by our own code. A sandbox step kept failing, the program chose a helper for it four times,
  and each was refused because one helper was capped at 24 per mission while groups were capped at 150; 56 had started.
  The same cap ended one EPL mission on 28 December.
- **EPL**: "winners averaged 40.7 points at matchweek 18" was not printed by any call (the printed mean was 41.86), so
  partial was right. The first half of its stated gap was stale: the final judge, shown its earlier refusals, repeated a
  claim the finished answer no longer made. Its arithmetic check also wrote a meaningless expression for the 40.7.

| Owner choice (1 January) | Change |
| --- | --- |
| Remove the cap, then the 150 cap too | No cap on how many sub-agents a mission starts. A plan still starts at most 50 lanes, 12 at once. |
| Hide earlier verdicts from the final judge | The final judge sees earlier drafts, verdicts and pivot notes only as blank places. |

What still bounds a run: the 90-minute answer limit (not on panel notebooks), the stall detector, each sub-agent's own
step budget, the mission's delegated-call allowance and the model quotas. A memory the model wrote itself at a part
boundary may still hold a verdict in prose. Neither change has run live.


## Panel rounds 20270101-010427 and 20270101-024033 (read on 1 January)

Round 010427 (code 2001c8b, 96 minutes): EPL verified; AURATE, GOLD and SPX partial. Round 024033 (code ebdee5c, the
first without the sub-agent caps, 110 minutes): AURATE (131 sub-agents) and SPX verified; EPL (39) and GOLD (25) partial.
All figures below come from the panel records. Nothing was changed in code.

- AURATE 010427: a sub-agent stated an 80% band of 2.75% to 4.92% for January 2027; its forecast returned 3.56% to
  3.61%. Both numbers appear elsewhere in the run, so the trimming kept them. The final claim check flagged them, no
  rewrite followed it, and the final judge refused the answer.
- SPX 010427: all five simple rules ran. A sub-agent mistyped several table rows (24-month RWD RMSE 683.2 against a
  printed 550). The trimming rightly removed them, the lead did not get the printed values and wrote that only two rules
  were tested.
- GOLD 010427: a sub-agent reported that its forecast pack was built; its three `forecast_report` calls had all failed.
  The lead looked for the files, repeated one step and stalled. Since 27 December 39 of 5,272 sub-agent reports came from
  an agent for which a forecast or driver tool never succeeded; few claimed success.
- The sum check reads an en dash used as a minus sign as positive: 2 of 132 sum findings since 30 December are this false
  alarm, one on AURATE 010427.
- EPL 024033: a resumed sub-agent's report reached the lead with all 20 standings rows removed. Two faults in our code:
  `table_cells.evidence_cells` does not read a downloaded table's `first_rows`, or a club written with its rank
  ("1 Arsenal"), so the real rows were compared only with blank and earlier-season tables; and the trimming removes any
  line holding a flagged value, so the values of rows 6 to 20 (which no tool printed) also removed rows 1 to 5 (which one
  did). The lead reread the empty report and stalled.
- GOLD 024033: the judge refused a drift forecast with an under-covering band and missing driver series, which the answer
  itself states.

## Fixes from the rounds of 1 January (owner's picks, built test first)

- b872013c: a downloaded table's `first_rows` and ranked club names are read; a figure wrong only for its table row
  removes that row alone; a trimmed report shows what the sub-agent's calls printed; a report names tools whose every
  call failed; the sum check reads a dash minus; a final answer whose claim check flags a figure is rewritten once (up to
  two more model calls when it triggers).
- 9985295e: only a forecast range tied to a step blocks. Ranges tied to none, wrong centre spans among them, are a note
  under the answer. All 7 missions failed by the range check since 27 December were on untied ranges.
- Both passed the full gate (6,858 tests, 307 web, corpus 345). Neither had run in a panel round when this was written.
- Reading downloaded rows newly flags 48 table cells in four saved Premier League answers; one of those runs was checked
  and the flagged row had been printed by no tool. The other three were not checked the same way.
- Round 20270101-043011: 2 verified, 2 partial, 97 minutes. Round 20270101-060717 (old code): 4 partial, 162 minutes,
  245 sub-agents in the cash rate mission.

## First round on the 1 January fixes, and two more fixes (c39d900f)

- Round 20270101-084939 (old code): cash rate verified; Premier League, Gold and S&P 500 partial.
- Round 20270101-101614 (130971f4, first on the fixes above): cash rate and Gold verified, 75 minutes. S&P 500 partial
  only because `baseline_compared` read the lead's calls and not a sub-agent's backtest of the same saved series. Premier
  League partial: a sub-agent reported a projection with results and a chart that no call had made, and the answer said
  the files were generated.
- The printed-output and failed-tool lines appeared in all four missions; one final answer was rewritten for flagged
  figures.
- c39d900f (owner's picks): a sub-agent's backtest of the same saved series file counts for the baseline comparison only;
  a sub-agent's report states the files its task asked it to make that no call made.
- Replayed on saved records: the three failures since 27 December with such a backtest no longer block (two pass, one
  becomes a note). The file line would apply to 224 of 6,189 reports; a random sample of 14 were all requested outputs.
- Full gate passed: 6,871 tests, 307 web, corpus 345. Neither change had run in a panel round when this was written.

## Round 20270101-113109 and two small fixes (df63211e)

- Round 20270101-113109 (130971f4): cash rate and S&P 500 verified; Premier League and Gold partial.
- Premier League: two correct points-per-game cells were called wrong because a printed working ("2.277778 × 20 =
  45.56 + 41 = 86.56") was read as a table row. The mission would still have been partial: the final judge also objected
  to congestion penalties with no evidence behind them.
- Gold: partial for a real reason. The forecast ran 13 months, and the backtest run after it used 12; the answer says the
  13th month has no backtest support.
- df63211e (owner's picks): a line with "=" is not read as a table row or header (on saved records since 27 December it
  clears those 2 cells and flags nothing new); the horizon refusal now names the backtest_series call (3 of 260 missions
  ended partial this way).
- `_horizon_backtest_step` in `runtime/goal.py` has no caller since the model-led pipeline; it was left as it is.
- Full gate passed: 6,874 tests, 307 web, corpus 345. Neither change had run in a panel round when this was written.

## Round 20270101-123606 (code 29a9ac3): 0 verified, 4 partial, 3 h 38 min

The first round with c39d900f. It did not include df63211e. AUD cash rate ended at 13:11, gold at 13:14, S&P 500 at 13:31 and the
Premier League at 16:11, so the Premier League set the round time (141 sub-agents).

| Mission | Reason given | What the records show |
| --- | --- | --- |
| Premier League | Arsenal and Liverpool forecasts not completed: input files not mounted | A harness gap, below |
| Gold | The forecast was never compared with the simple baselines | A backtest ran, on a different file with the same values, below |
| AUD cash rate | The rising centre line contradicts the RBA's assumption and the bank forecasts; combination scores empty | Judge's finding, not verified |
| S&P 500 | The centre line does not follow the backtest verdict; the scenario composite does not add up | Judge's finding, not verified |

- **Files from earlier sub-agents are not auto-mounted.** A new sub-agent's history is seeded with the lead's own tool results only
  (`seed_history` drops `subagent` entries), so `_auto_carry` cannot see files that earlier sub-agents wrote. The lead's later tasks
  named those files without run ids. Since 27 December, 396 code runs in 84 of 264 missions failed reading a carried file the mission
  had already made; 390 were sub-agent runs.
- **Gold.** Three sub-agents saved the same 323 monthly values under three file names. The forecasts used two of them and the backtest
  the third, so the same-file rule from c39d900f did not count it. The records do not show whether the backtest would then have passed.
- **Machine load (outside Prophet).** From 13:45:45 ten orphaned busy loops, started by a test run in another project on this Mac,
  each used most of a core (load about 22 on 15 cores). The other three missions had already ended. The Premier League was 69
  minutes in; how much the load slowed it cannot be told from these records.
- Nothing was changed for this round. The owner decides what is built next.

### Fixes for that round (85d21f3f)

Owner, 1 January 2027: mount the files, match backtests by values, stop the busy loops (done about 18:08; only those ten processes).

- **Files.** A sub-agent's cells now get the runs the lead had when the sub-agent started, mounted at `in/carried/` as the lead's are.
  Its prompt and history are unchanged. Over the 40-file limit, files the code names are kept first, then the newest.
- **Same data.** `timesfm_forecast`, `forecast_report` and `backtest_series` record a digest of the values they read. A sub-agent's
  backtest counts when it ran on the same saved file or the same values. Dates are left out of the digest.
- **Replay of the gold mission.** With digests it is no longer "never compared". It would still be partial: the forecast runs 13 months
  and that backtest covered 12. The refusal names the 13-step backtest to run.
- **Gate.** 6881 passed, 6 skipped; web 307 passed; corpus check PASS (345).
- **Not yet seen live.** The round that started at 16:14 runs dc23d6a0 and has neither fix.

## Round 20270101-195714, the first with 85d21f3f (code 90b8fcf)

Measured from the panel loop log and the saved corpus. 19:57 to 21:44 (1 h 47 min).

| Mission | Result | Sub-agents |
| --- | --- | --- |
| AURATE | verified | 73 |
| SPX | verified | 14 |
| EPL | partial: two forecasts (98 % and 42 % title chance) not reconciled; six figures no call printed | 39 |
| GOLD | partial: `answer_forecast_stored` said no forecast result was stored; one figure no call printed | 33 |

- Same-values matching ran live: GOLD and SPX stored `series_digest` on their results.
- GOLD's refusal looks like a harness gap: sub-agents ran TimesFM (2 calls) and `forecast_report` (4), but
  `_forecast_record` reads the lead's calls only. Not yet replayed or changed.
- AURATE still had failed file reads: a downloaded PDF asked for under `in/` (only run outputs are mounted) and
  paths such as `in/carried/out/…`, which do not exist.
- The round before it (20270101-161459, code dc23d6a, no fix) ended at 19:57 with no recorded outcome for AURATE and
  GOLD. The data disk filled at about 19:51 (Docker crashed with "no space left on device"); that this caused the
  missing outcomes is likely but not proven.

## A sub-agent's forecast counts (dc3058e0, owner, 1 January 2027)

- Replay of the GOLD mission above: the only blocking check was `answer_forecast_stored`; after the change none
  blocks. One figure (1.233) is still flagged as unprinted, so this does not show the mission would have been verified.
- Gate: first run 6885 passed, 1 failed (`test_job_streams_a_command_and_records_success`, which passed three times
  alone; the job reads "succeeded" just before its file is written). Second run: 6886 passed, 6 skipped, corpus check
  PASS (345 re-checked). The timing race in that test is not fixed.

## Round 20270101-214550 (code 90b8fcf): no outcome for any mission

- All four ended "TimeoutError" after about 45 minutes: the API did not answer for the panel's 10-minute allowance.
- The four missions wrote 807 events in 22:10 to 22:19 and 32 in 22:20 to 22:29. Swap was 14.9 of 16 GB afterwards.
- Most likely cause, not proven: the full gate (its corpus check ran about 30 minutes) shared the Mac with the round.
  Run the gate with fewer corpus workers, or between rounds, while the panel loop is on.
- At 22:33 the restarted API did not come up in 60 s ("database is locked"); launchd restarted the loop and the API
  served f5a2946 from 22:36.

## Round 20270102-011406, the first with dc3058e0 (code 464fc7f)

Measured from the panel loop log and the saved corpus. 01:14 to 03:49 (2 h 36 min).

| Mission | Result | Sub-agents |
| --- | --- | --- |
| AURATE | verified | 75 |
| SPX | verified | 8 |
| EPL | partial: a wrong sum (Brighton 73.625, its own formula gives 72.8); called downloaded match data synthetic | 102 |
| GOLD | partial: one figure (189) found in no tool output | 29 |

- The forecast fix was not exercised: no GOLD sentence was read as a forecast claim this time.
- EPL wrote that the real date is 2025. The run's context states today's date; the model did not accept it. Found in
  2 of 274 panel answers since 27 December, both EPL.
- Some reads of carried files still fail (EPL 2, GOLD 4, AURATE 4 calls), some on paths such as `in/carried/out/…`.
- The round before it (20270101-223624, code f5a2946) finished normally: GOLD verified, three partial.

## The date line says past dates are past (c8a5621c, owner, 2 January 2027)

- The run's date line now also says a date on or before today is in the past, and that downloaded data with such dates
  is not to be called synthetic or simulated. Not yet seen in a finished round.
- Gate at reduced load (pytest 2 workers, corpus check 3): 6887 passed, 6 skipped; web 307 passed; corpus check PASS
  (345 re-checked).

## Round 20270102-034949 (code 464fc7f)

03:49 to 07:12 (3 h 22 min).

| Mission | Result | Sub-agents |
| --- | --- | --- |
| AURATE | verified | 146 |
| GOLD | verified | 26 |
| EPL | partial: the season simulation never ran; ranges presented without it | 98 |
| SPX | partial: a forecast result stated, and no forecast tool ran in any agent (refusal correct) | 44 |

- Since 27 December, 11 of 278 panel answers were refused for a forecast no tool had made.
- `sandbox_python` refused 168 calls in 29 missions since 27 December for a bad `carry` item: the model typed a
  sub-agent id (`a134`) or a mistyped run id in place of the 32-character run id. 14 were in this EPL mission.

## A carried file is found by its name when the run id is wrong (b1a62c3e, owner, 2 January 2027)

- Replay of the ledgers since 27 December: of 168 refused cells, 77 would now find every file (an upper bound: it
  counts every earlier run in the mission, some of which a sub-agent could not see), about 31 would be refused with
  the runs listed, and about 60 named a file no earlier run had written. Not yet seen in a finished round.
- Gate at reduced load: 6896 passed, 6 skipped; web 307 passed; corpus check PASS (345 re-checked).

## Round 20270102-112341, the first with c8a5621c and b1a62c3e (code ea79bab)

- Cash rate and S&P 500 verified; Premier League and Gold partial. Took 3 h 21 min.
- Both refusals were right. Premier League gave an average of winners' points as 93.4; the listed seasons sum to
  92.4, and no code cell had computed the list although the answer credits football-data.co.uk. Gold gave interval
  multipliers 0.7895 and 1.3332 that no tool printed; 3,797.88 x 1.3332 is 5,063.33, not the 5,070.50 shown.
- Carry by name: used once. Three refusals listed several makers. Gold's four bad carries named a sub-agent id for a
  file that no run had written yet, so refusing was right.
- No answer called downloaded data synthetic (seen in 2 of 274 before, so one round shows little).
- 158 of 558 code cells failed; 56 were KeyError, 27 of them on 'home_team'.

## A failed cell is told the columns of its data files (35d97dba, owner, 2 January 2027)

- Replayed on round 20270102-112341: of 60 cells whose last error was a KeyError, 54 would have had the columns or keys
  listed, 5 the saved-series hint as before, 1 nothing. Whether the model then fails less is not yet seen.
- Gate at reduced load: 6905 passed, 6 skipped; web 307 passed; corpus check PASS (345 re-checked).

## Round 20270102-181627, the first with the column listing (code b6f7eee)

- Gold and S&P 500 verified; cash rate and Premier League partial. Took 3 h 57 min.
- Both refusals were right. Cash rate: the weighted year-end values stated (4.55, 3.65, 3.40) are not what its own
  scenarios give (4.66, 3.69, 3.38). Premier League: its standings table gives goals against that no printed table
  holds (Arsenal 19; the BBC row it had read says 16).
- Column listing: shown on 101 of 115 KeyError cells. No clear effect: KeyError was 11.3% of code runs (10.8% and
  8.2% in the two rounds before), and the next cell succeeded after 64% of them (72% and 45% before). All failed
  cells: 21% (27% and 34% before). One round cannot settle it.

## Round 20270102-221321, and a fault in the column listing (fixed in 8297f8c7)

- Premier League, Gold and S&P 500 verified; cash rate partial, stopped for repeating a file inspection whose output
  was cut (1 of 28 missions since 2 January ended that way).
- Fault: 64 Gold cells opened `in/carried/<run id>/out/<name>`, which the sandbox reads as `in/carried/<name>`; the
  listing looked for the path as written and said nothing. Only 12 of the round's 78 KeyError cells had a list.
  Replayed with the fix, all 78 get one.
- So the round says little about the listing: KeyError was 8.0% of code runs (11.3% the round before), mostly unhinted.
- Gate at reduced load: 6907 passed, 6 skipped; web 307 passed; corpus check PASS (345 re-checked).
