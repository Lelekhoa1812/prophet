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
- Model order: check the 550B again before deciding (it answered again on 30 December).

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
| Browser checks: home toggle, Stop note, panel series picker | passed |
| Browser check: live draft label | open, waiting for a run to draft |
| 550B answers again (30 December); chain unchanged, it is already first | test runs on the four goals in progress |
| Re-run gold and S&P 500; harder research missions | gold and S&P 500 done on the 120B; the other five to re-run |
| Chain order | owner asked for a 550B retest first; ask again with its results |
