# Quality loop, 2026-12-28

Owner goal: keep auditing and refining Prophet until handover quality is excellent. Facts still block. Process gates that
choose the next step for the model are loosened. The 15 % improvement bar is not moved. Fast-mode stays off.

## ADR-20261228-1: the model plans; code checks facts

**Status.** Accepted for this loop.

**Context.** Architecture section 13 (2026-12-22) already said the model writes the research plan and only facts block.
The loop still withheld `finish` after a refusal, stripped `delegate`/`lanes` after five research rounds, ordered the next
checklist item on a stall, and blocked `baseline_compared` when the history could never be backtested.

**Decision.**
- Finish stays on offer after a refused finish. The refusal text is the repair. A repeated identical finish is still a stall.
- The draft-after-five-rounds note stays. `delegate` and `lanes` stay on offer.
- The stall notice names an open item without ordering it.
- After a repeated identical result, the next planner step starts at the next model in the chain. Chain order is unchanged.
- A short-series backtest refusal names the longest horizon that fits and asks for more history.
- `baseline_compared` is advice when the history cannot cover the delivered horizon. A long history with no backtest still blocks.
- `planner.v48` names geopolitical and industrial lenses. `planner.v49` keeps those lenses and stops ordering the first
  forecast step. `planner.v50` lets a playbook be read when that kind of work would help. `evaluator.v20` names what is
  missing and does not order the next step. `composer.v15` asks for size, lag, counter-evidence, outside view
  and dated triggers as writing advice, not as a coverage quota.
- The harness no longer starts official-series, driver-scan or panel research of its own. It still repairs a table claim
  and five sandbox failures.
- Finish is not intercepted to demand a driver map. The empty-map note is advice on the plan step.
- After refused lane plans, lanes stay on offer. The note says the refusals happened.
- The checklist lists open items without marking one as next. Short-call and idle notes do not order the next step.
- Blend and rule-fallback backtests use the series calendar, as `backtest_series` already did.
- Volatility and risk appetite sit in the economic dimension. Policy uncertainty is a family on the catalogues that need it.
- A short dated history still gets the asked forecast. The pack carries a history note; the backtest stays unscored.
- `driver_map` reads `records`, `drivers`, a `driver_map` wrapper, a finding written at the top level, and a missing `kind`
  as researched. Evidence is still required.
- `driver_map` also reads findings, benchmarks and figures wrapped as `{record: [...]}`, and kind `judgement` as researched.
  A finding with no evidence is still refused.
- `timesfm_forecast` accepts `goal`, `title`, `calibrate` and `tilt` and records them as ignored. `backtest_series` reads
  `series`, `period` and `origins`.
- Checklist items and progress events no longer name a next step. The last-turn note offers the driver map without ordering it.
- After several research rounds the draft note says a draft is worth writing. It does not order the next step.
- A stall notice still names an open checklist item as information, even though items are no longer marked next.
- Live neighbouring names are read: forecast_report pack fields, agent_messages `report`, driver_map `as_of`/`regime`/`basis`,
  and a kind copied from the tool help.
- The code-written view block lists traced driver findings that have a route even when no source sized the push.
- Live neighbouring names still refused on 2026-12-28 are read: `web_fetch` `urls` and empty `queries`,
  `download_market_prices` `start_date`/`end_date`, `load_tools` null `group`/`limit`, and a `context_files` write
  that omitted description and purpose. The series checklist detail states the stored page; it does not order a call.
- Further live neighbouring names are read: `driver_map` domain `rates` is taken from the target, unused pack fields
  are dropped, `web_search` `queries`, `web_fetch` `passages_per_page`, `download_web_data` `source` as url,
  `context_files` space `shared` and `carry`, `timesfm_forecast` `price`, and `backtest_series` `metrics`.
  The driver_map plan result offers catalogue advice; it does not name a next step.
- Pivot and continue notes name the exhausted path and leave finish on offer. They do not order finish.
- The reader-review note leaves finish on offer. It does not order finish.
- The stall notice names an open item as information. It does not say to choose a different step.
- `planner.v51` weighs hypotheses and loads a deferred contract when arguments are not shown. It does not order which
  hypothesis to follow first, or require a load before the first call.
- The console working line after a judgement is "Planning".
- `download_market_prices` reads FRED's code `SP500` as `^GSPC`.
- The sub-agent pivot note names the repeated result and leaves search, another page, and finish available.
- A repeated lane plan names the reports already stored. It does not order the next step.
- `compactor.v3` records where the work stopped. It does not order a single next step.
- The lead pivot names the exhausted path and leaves other routes and finish available. It does not order a change of strategy.
- The last-turn note leaves a finish on offer. It does not order finish.
- `planner.v52` names the catalogue as a route for a published statistic. It does not require that lookup before a web search.
- Fetch refusals name the failed address. They do not order another page or source.
- A board claim reads `angle` as the topic. An empty topic is still refused.
- An HTTP 403 on `download_open_data` names the status. It does not claim the series is missing. A 404 still names a missing series.
- Stale-mirror, repeated web-download, catalogue, search-cooldown, deferred-tool, and denied-tool notes name remaining routes. They do not order the next source, load, or tool.
- `planner.v53` leaves another approach and finish on offer. It does not order a change of approach, or finish when the pieces are in or the budget is nearly spent.
- Live look-up tools read several `queries` on `web_search` as the first angle, and `urls` on `web_fetch` as the page. The live wrapper no longer strips those names before the tool sees them.
- The budget note and the draft-due note leave a finish on offer. They do not order finish.
- A delivered answer that copied a clip marker drops the incomplete sentence the clip cut mid-word.
- Last-turn, lead-pivot, sub-agent-pivot, refused-question, and failure-streak notes name the fact. They do not order against repeating, sending, or changing the approach.
- A researcher lane is told that `driver_map` can record a driver it found. The brief does not order a record before finish.
- A stored `driver_map` record sent as `records`, or with action omitted, still counts in driver state, the view block, and the impact map.
- `timesfm_forecast` and `forecast_report` read `series` and `period`, the names `backtest_series` already reads. A different model name is still refused.
- The finish-refused note and the sub-agent continue note name the fact. They do not order a tool call or forbid a repeat.
- The console chart shows the pack history note and the series provenance label. A quick forecast keeps Stop while it waits for an answer.
- `API.md` names `checkpoint` and `interrupted` as unfinished, and documents `POST /api/missions/{id}/resume`.
- The sports league catalogue suggests social and political families. Those remain suggestions.
- An approval question offers Approve and Reject. Skip stays on ordinary questions.
- The forecast pack names the series source and prints the short-history note. It does not call an unrecorded series "Your data".
- A retry after a start that failed with 503 returns the first mission. It creates no second row.
- The sub-agent stall note, the repeat-error note, the harness table-claim brief, and official-series grain notes name facts. They do not order the next move.
- A consequences plan with no factors is named as thin. Code still adds no factor.

**Rejected.** Restoring `fundamentals_covered` or `driver_transmission` as finish blocks. Reordering `NIM_DEFAULT_CHAIN`
without a fairer GLM vs 120B test and an owner decision.

**Consequences.** Missions on short histories can finish with an honest "too short to compare" sentence. Fallback planners
that repeat get a different model on the next step. Live completion rate on fallback models is not yet remeasured.

## Definition of done for this loop

| ID | Item | Status |
|---|---|---|
| D1 | Short-series backtest names the longest fitting horizon | tests in `test_short_series_hint.py` |
| D2 | Short history makes `baseline_compared` advice | tests in `test_short_history_baseline.py` |
| D3 | Repeat sends the next plan to the next chain model | tests in `test_repeat_next_model.py` |
| D4 | Finish stays on offer; stall notice does not order the checklist | tests in `test_loosen_rigid_controls.py` |
| D5 | Notebook Continue/Resume refreshes notebook state; question cards keep line breaks | `web/tests/question-and-notebook.test.ts` |
| D6 | Full offline gate (`scripts/check.sh`) | passed 2026-12-29: pytest 6432 passed, 6 skipped; web 290 pass; typecheck; corpus check PASS |
| D7 | Probe 550B; if still 404, fairer GLM vs 120B comparison | 550B still HTTP 404 on all seven slots on 2026-12-29; 120B, nano, Laguna and GLM answered the schema probe; fairer comparison open |
| D8 | Harder live research missions on non-direct factors | 2026-12-28 evening: GPR `4f08ce3b` and EPL `84cdd371` finished partial on 8017; neither recorded a driver map. 2026-12-29: UK energy `24c477a6` finished partial on 8017, 7339 chars, no driver map, no view block. China steel `c781690c` is still running on 8017 after the computer restart; steps 142, 231 and 266 recorded traced findings and the code-written view block is 6096 characters |
| D9 | Owner decision on GLM ahead of 120B | ask after D7 |
| D10 | Impact map on stalled runs; scorecard sample size; judge calibration | open |
| D11 | Finish is not intercepted for an empty driver map | tests in `test_loosen_remaining_controls.py` |
| D12 | Refused lanes stay on offer (amended 31 December: not for the one decision after three refusals in a row) | tests in `test_loosen_remaining_controls.py`, `test_refused_lanes_pause.py` |
| D13 | Checklist does not mark a next item | tests in `test_checklist_without_order.py` and `test_checklist_has_no_next.py` |
| D14 | Short monthly history still gets the asked forecast | tests in `test_short_history_forecast.py` |
| D15 | `driver_map` reads the names live planners send | tests in `test_driver_map_aliases.py` |
| D16 | Forecast and backtest tools accept neighbouring argument names | tests in `test_forecast_arg_aliases.py` |
| D17 | Draft-due note does not order the next step | tests in `test_draft_note_without_order.py` |
| D18 | Stall notice still names an open item without a next mark | tests in `test_stall_names_open_item.py` |
| D19 | Live pack, report and driver_map neighbouring names are read | tests in `test_live_arg_aliases.py` |
| D20 | Unsized traced drivers still appear in the view block | tests in `test_view_block_unsized_drivers.py` |
| D21 | FreeRouter default-endpoint tests ignore a local `.env` override | `test_providers.py` |
| D22 | Remaining live neighbouring names and empty optional fields are read | tests in `test_remaining_live_aliases.py` |
| D23 | Planner prompt does not order the first forecast step | `planner.v49`; `test_planner_does_not_order_first_step.py` |
| D24 | Remaining live neighbouring names from 25–28 December are read | tests in `test_still_refused_live_names.py` |
| D25 | Prompts and pivot notes do not order the next step or finish | `planner.v50`, `evaluator.v20`; `test_prompts_do_not_order_next_step.py` |
| D26 | Reader-review note does not order finish | `test_prompts_do_not_order_next_step.py` |
| D27 | Stall notice does not order a different step | `test_stall_names_open_item.py` |
| D28 | Planner does not order hypothesis sequence or a load-before-call | `planner.v51`; `test_prompts_do_not_order_next_step.py` |
| D29 | Console working line does not name a next step | `web/tests/current-activity.test.ts` |
| D30 | FRED code SP500 is read as ^GSPC | `tests/prophet_agent/opendata/test_market_prices.py` |
| D31 | Sub-agent pivot does not order the next search or finish | `test_prompts_do_not_order_next_step.py` |
| D32 | Repeated lane plan does not order the next step | `test_lanes.py` |
| D33 | Compactor does not order a single next step | `compactor.v3`; `test_prompts_do_not_order_next_step.py` |
| D34 | Lead pivot does not order a change of strategy | `test_prompts_do_not_order_next_step.py` |
| D35 | Last-turn note does not order finish | `test_prompts_do_not_order_next_step.py` |
| D36 | Planner does not require catalogue lookup before web search | `planner.v52`; `test_prompts_do_not_order_next_step.py` |
| D37 | Fetch and open-data refusals do not order the next source | `test_prompts_do_not_order_next_step.py` |
| D38 | Board claim reads `angle` as topic | `test_lanes.py` |
| D39 | HTTP 403 on open-data download does not claim the series is missing | `test_download_status_not_missing.py` |
| D40 | Stale, catalogue, search, load, and deny notes do not order the next route | `test_opendata_tools.py`, `test_research_search.py`, `test_capability_loading.py`, `test_tool_deny.py` |
| D41 | Planner does not order a change of approach or finish | `planner.v53`; `test_prompts_do_not_order_next_step.py` |
| D42 | Live `web_search` reads several `queries`; live `web_fetch` reads `urls` | tests in `test_remaining_live_aliases.py` |
| D43 | Budget and draft-due notes leave finish on offer | `test_prompts_do_not_order_next_step.py`, `test_draft_note_without_order.py` |
| D44 | Delivered answer drops planner evidence dump and clip markers | `test_answer_without_planner_notes.py` |
| D45 | A clipped delivered sentence is not left mid-word | `test_answer_without_planner_notes.py` |
| D46 | Last-turn, pivot, and failure-streak notes do not order against repeating or changing approach | `test_prompts_do_not_order_next_step.py` |
| D47 | Researcher lane brief does not order a driver record before finish | `test_lanes.py` |
| D48 | Alias `driver_map` records still count after the call | `test_driver_map_alias_readback.py` |
| D49 | Forecast tools read `series` and `period` | `test_forecast_series_period_aliases.py` |
| D50 | Finish-refused and sub-agent continue notes do not order the next move | `test_prompts_do_not_order_next_step.py` |
| D51 | Chart shows history note and provenance label | `test_history_note_on_artifacts.py`, `test_forecast_provenance_label.py`, `web/tests/history-note.test.ts`, `web/tests/provenance-label.test.ts` |
| D52 | Quick forecast keeps Stop while waiting for an answer | `web/tests/stop-while-waiting.test.ts`; console check on 8018 |
| D53 | `API.md` names checkpoint, interrupted, and resume | `test_api_md_checkpoint_resume.py` |
| D54 | Sports league catalogue suggests social and political families | `test_sports_league_macro_families.py` |
| D55 | Approval question does not offer Skip | `web/tests/approval-skip.test.ts` |
| D56 | Pack chart names the source and prints the history note | `test_pack_history_note.py` |
| D57 | Retry after start 503 returns the first mission | `test_idempotency_after_start_503.py` |
| D58 | Remaining stall, repeat, harness and grain notes do not order the next move | `test_remaining_process_notes.py` |
| D59 | Empty consequences plan is named as thin | `test_consequences_plan_without_factors.py` |
| D60 | Notebook turns can ask to approve each save or send | `test_notebook_approve_actions.py`, `web/tests/create-turn-body.test.ts`, `web/tests/notebook-approve-actions.test.ts`; console check on 8018 |
| D61 | Lead listing shows the full `driver_map` contract | `test_driver_map_contract_visible.py` |
| D62 | Finish-refused, fact-check, stall, repeat and sub-agent pivot notes do not order the next move | `test_finish_notes_name_the_gap.py` |
| D63 | Plan question does not offer Skip | `web/tests/plan-skip.test.ts` |
| D64 | `API.md` says a start 503 after create still binds the Idempotency-Key | `test_api_md_checkpoint_resume.py` |
| D65 | `save_table` keeps the live inline `columns`/`table` call | `test_save_table_live_names.py` |
| D66 | `control_lab`, `calibrate_intervals` and `panel_backtest` read `series` and `period` | `test_timesfm_lab_aliases.py` |
| D67 | Remaining lookup, download, lane, sandbox and scan notes name the fact | `test_remaining_notes_name_facts.py` |
| D68 | Report cover names the series source and does not claim nothing is synthetic | `test_report_cover_provenance.py` |
| D69 | Notebook turns can ask to approve a plan before the first tool runs | `test_notebook_plan_first.py`, `web/tests/create-turn-body.test.ts`, `web/tests/notebook-plan-first.test.ts` |
| D70 | `driver_map` reads findings, benchmarks and figures wrapped as `{record: [...]}`, and kind `judgement` as researched | `test_driver_map_record_wrappers.py` |
| D71 | Cancel closes a paused `checkpoint`, `budget_exhausted`, `iteration_budget` or `interrupted` turn | `test_cancel_paused_turns.py` |

## TODO still open

1. Probe `nvidia/nemotron-3-ultra-550b-a55b`. Still HTTP 404 on all seven key slots on 2026-12-29.
2. If it is still 404, rerun GLM against 120B on four or more goals, two runs each, one fixed judge, and read the answers.
3. Ask the owner before changing `NIM_DEFAULT_CHAIN`.
4. Live harder missions: macro/micro consequences, not only the easy panel goals. Use a port other than 8010. AU cash-rate mission `e86804d7` completed on 8017: 6177 characters, measured unemployment channel separated from judgement, political and social responses named, no `driver_map`, no view block. China steel `c781690c` is still running on 8017 after the computer restart; successful `driver_map` records are stored and the view block lists the traced findings. Early records failed because findings arrived as `{record: [...]}` wrappers; those lists are now read.
5. Impact map missing on stalled write-ups. The view block now lists unsized traced findings. Live China steel already prints that block from the stored record; the delivered answer is still open.
6. Do not touch `data/panel_loop/`, port 8010, launchd, or SharePoint. Do not deploy.
7. GPR threats/acts in the view block and VIX family labels are in the working tree; keep them covered by tests.
8. `if_wrong` still refuses a question that does not say what a wrong guess would change (decision R1, 2026-11-22).
9. `forecast_owed` still sends a forecast question back once when no forecast and no estimates are stored.
