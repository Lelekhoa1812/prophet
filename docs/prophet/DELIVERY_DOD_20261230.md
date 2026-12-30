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
