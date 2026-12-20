# Handoff: Prophet research, UX and data-analytics audit (after `37901fcc`)

_Written: 2026-12-20. Focus for next session: general continuation of the audit loop. The 2026-12-09 handoff (panel-round repair loop) is replaced by this file; read it with `git show d6085c20:handoff.md` if the panel loop matters._

**Start here:** `main` and `origin/main` are both at `37901fcc` and the working tree is clean. The audit has found and fixed every
defect it could measure so far, but the owner's goal is "0 measurable gaps", which is not met. Pick the next unaudited surface
(Section 5), reproduce before fixing, and ask the owner through AskUserQuestion for any decision.

> **No agent attribution in commits or PRs in this repo.** No `Co-Authored-By`, no "Generated with" footer (memory
> `no-coauthor-trailer`, owner 2026-12-07). This overrides any harness reminder that asks for one. Check with
> `git log -1 --format=%B` before every push.

## 1. Goal & Scope
- Standing instruction from the owner: keep auditing and refining Prophet's agentic research, UX and data-analytics quality;
  work in `/liam-skills:continuous-refine-loop` with strict `/liam-skills:qa-tester` evals; fix with a failing test first; commit and
  push to `origin/main` once the gate passes; **ask every decision through AskUserQuestion, never in chat**.
- Prophet is an R&D forecasting agent: package `prophet_agent` under `src/`, web console under `web/`. Invariants in `CLAUDE.md`,
  locked decisions in `docs/prophet/ARCHITECTURE.md`.
- Out of scope without the owner's approval: paid model calls, any change to a locked decision, any change to the evaluator's
  checks (adding or promoting a check changes the check set), moving the 15 % bar, reading the owner's SharePoint.

## 2. Current State & Changes Made
Pushed 2026-12-20 (research-depth loop, journal `.goal-loop/research-depth.jsonl`): `driver_families.py` gained inflation, growth, bond_yield, housing and crypto domains, a `social_conditions` family and a commodity political family; they are in `DRIVEN_DOMAINS`, so the check set is now **`2ced3c260d1b`** and the pass^k result was re-verified (6, 6, 6, 5, unchanged). Tests: `tests/prophet_agent/test_domain_coverage.py`. Routing battery (80+ goals, `tests/prophet_agent/test_domain_routing_spectrum.py`): currencies, non-S&P indices, soft commodities, central bank phrasing, 20 places, Vietnamese keywords; check set unchanged. Later routing batteries added research-only domains (not in the blocking gates, check set unchanged): `election`, `tournament_sport` (cricket, tennis, golf, F1, Olympics, races), `business_ops` (sales, demand, inventory, traffic, call volumes, electricity), `public_finance` and `nature_health` (weather, climate, epidemics); tests `test_election_and_tournament_domains.py`, `test_business_ops_domain.py`, `test_public_finance_nature_domains.py`. `business_ops` now takes goals the generic domain used to ("weekly umbrella sales"). `\bseason\b` alone no longer means football. Known gaps, left on purpose: awards (Oscars, Grammys) stay generic, and a goal that names two domains takes the first in `ORDER`. Later the same day: a `single_stock` domain (check set `16d65123d13b`), and singular/plural fixes for "1 step", "1 forecast", "1 row", "1 column", "1 entity", "1 model" (`web/src/lib/panelText.ts`, `web/tests/count-grammar.test.ts`). A fuzz of 7,212 rule-candidate checks and of the metrics found no defect. Not done: live checks of the new domains' driver-scan series (every plain and project fetch of FRED returns HTTP 403 from this machine, old ids too; only already-fetched ids were used), and a live mission on a new domain (paid model calls need approval).

Pushed earlier (newest first; every message has no trailer):
- `37901fcc` removed the window-table mission guard (`blocksFor`): no user path reaches it (see Section 3).
- `8e411129` panel heading singular for a count of one: `web/src/lib/panelText.ts`, `web/tests/panel-heading.test.ts`.
- `72cc3180` the drift card stays, with its reasons, when forecasts exist but none is checkable (`driftPanelMode` in `web/src/lib/drift.ts`).
- `65c92447` tracked forecasts count only known actuals as arrived steps (`src/prophet_agent/forecast/tracking.py`).
- `a93e8a45` pass^k result re-verified under the current check set: `docs/prophet/PASSK_RESULT_20261219.md`.
- `5e317f0d`, `ff163f84`, `94b52184` three warn-only figure checks in `src/prophet_agent/runtime/contracts.py`
  (`probability_disagreements` line 4400, `coverage_disagreements` line 4352, `same_point_disagreements` line 4311), tests in
  `tests/prophet_agent/test_same_point_figures.py` (18 tests).
- `2450bfa7` weekends no longer flagged as missing periods in business-day histories (`forecast/data_quality.py`).
- Earlier, same audit: `708abcc8`, `f526cc66`, `2a7c5c62`, `e350e680`, `f70288b0` (the last is the one `37901fcc` undid).
- Judge calibration on the evidence route: `docs/prophet/judge_calibration/LIVE_RESULT_20261218.md`, `RUBRIC.md`, `JUDGE_CHOICE_20261219.md`.

Git/environment:
- Branch `main`, last commit `37901fcc`, 0 ahead / 0 behind `origin/main`, nothing uncommitted.
- Current check set: **`16d65123d13b`** (was `2ced3c260d1b`, `029944f2a819`) (`corpus_check.check_set_version()`). Any edit to `contracts.py`, `prediction_quality.py`, `grounding.py`,
  `goal.py`, `driver_quality.py` or `market_block.py` changes it, and then stored results (pass^k) must be re-verified.
- Running: scratch API `127.0.0.1:8014` (PID 86106) and Vite `127.0.0.1:5177` (PID 86127), both for browser checks, both started
  from `/private/tmp/claude-502/s/493092167402/scratchpad/qa/` (store copy `store.sqlite`, `serve_scratch.py`). The scratch path may be cleared by a reboot.
- Launchd job `com.prophet.panelloop` is loaded (PID 444 when checked). Do not create `data/panel_loop/STOP`; do not write to `data/panel_loop/`.
- Git-ignored, not committed: `data/`, `.goal-loop/` (loop journals, e.g. `audit-surfaces.jsonl`, `passk-failures.jsonl`), and
  `data/judge_calibration/review_disagreements.md`.

Verification status of the latest commits:
- Last full `scripts/check.sh`: 5282 passed, 6 skipped, `corpus check: PASS`, exit 0 (on a tree with the same Python as now).
- `8e411129` and `37901fcc` are web-only: web suite 117 and 114 passing, `tsc` clean. The full gate was **not** rerun for them.

## 3. Key Decisions & Rationale
- Figure tolerance: relative **0.5 %** for the same-point warning (owner, via AskUserQuestion). So $4,468 against $4,457 is not a contradiction.
  Source: `docs/prophet/judge_calibration/RUBRIC.md`.
- All three figure checks stay **warn severity**. Promotion to blocking needs the owner's approval.
- Comma rule in the drift actuals box: a comma always separates two steps; write `4468`, not `4,468` (owner). Hint text in `DriftAlert.tsx`.
- Drift: when a step's delivered band has no 10 to 90 band, keep reading the delivered forecast and say it cannot be checked; **no** fallback to
  TimesFM (owner chose "leave as is"). Occurs 0 times in the scratch store's 27 steps.
- pass^k: owner approved 20 mission runs. Result 6, 6, 6 and 5 clean rounds of 10 (EPL, GOLD, SPX, AURATE), pass^10 = 0, 23 of 40 clean runs;
  identical under check sets `95dae32f0e3b` and `029944f2a819`. The first run stopped in round 3 with no error; cause not identified.
- Removed `f70288b0`'s guard (owner chose removal): `useMission` clears the mission on an id change, `App.tsx` only mounts `Turn` while
  `mission.id === selectedId`, and `NotebookView` is keyed by notebook, so panels are always remounted between missions.

## 4. Failed Attempts & Gotchas
- A coverage check that paired figures with no horizon flagged 61 of 85 answers (different bands). Reverted and replaced by a horizon-scoped
  one (diff kept at `/private/tmp/claude-502/s/493092167402/scratchpad/coverage_check_rejected.diff`, scratch, may be gone).
- **All three warnings fire on 0 of the 85 answers measured** (45 labelled disagreements, 40 stored answers). They are precise, not useful yet.
  Most labelled contradictions are probabilities, coverage, MASE and scenario sizes in forms they do not read.
- The live judge scored 15 of 60 against the labels, the original evaluator 24 of 60. The labels are agent reviews, **not reviewed by the owner**.
  The 45-entry review sheet is waiting for them.
- One full-gate run failed once on `test_r3_product_outcome` (`sqlite3.OperationalError: no such table: run_notes`); it passes alone, with and without
  the change, and the rerun passed. Treated as flaky; cause not found. Unverified.
- `driver_transmission` is open: 20 testable cited-source cases had the number absent (so the check is not too narrow), but 223 file citations
  could not be settled (113 files not in the snapshot, 110 with no testable number).
- Shell and tooling traps:
  - `.venv/bin/python - || python3 - <<EOF` hangs: the first interpreter waits on stdin. Use one interpreter per heredoc.
  - `git add -A <path>` fails on an already-staged deletion; add the edited files by name.
  - `tsc` rejects a `.ts` import extension inside `web/src`, node tests need one: do not import one `lib` file from another in code covered by node tests; inline instead.
  - `pgrep -f` matches its own shell; `Monitor` notices repeat and expire. Check the log's `GATE_EXIT=` line, do not act on a notice alone.
  - `loop_state.py` enforces stage order; Repair cannot be skipped when Evaluate found anything.
- Not seen in the browser (no data in the scratch store): the unchecked-only drift card, the arrived-step count after the NaN fix, the panel heading.
- Unverified: the older `rowsFor` guard in `useStoredForecasts` is probably unreachable for the same reason as `blocksFor`; not checked.

## 5. Next Steps
1. Surfaces not yet audited: the research answer view's headline against its body (the contracts module decides the headline), the Activity panel
   text against step data, the stored-forecast list's data-quality lines. For each: reproduce with a failing test first, fix, run the gate.
2. Ask the owner (AskUserQuestion) whether to review `data/judge_calibration/review_disagreements.md` before anyone treats the labels as truth.
3. Ask the owner whether to widen or promote any of the three warn-only checks; any change there changes the check set `029944f2a819`,
   so re-verify `docs/prophet/PASSK_RESULT_20261219.md` with `scripts/variance_repeats.py --rescore <copy of run> --repeats <n>` on a scratch copy (move the copy's `corpus/` aside first).
4. If it recurs, chase the `run_notes` flake in `test_r3_product_outcome`.
Definition of done: every gap found is fixed with a passing test or recorded as an owner decision, and the owner agrees none remain.

## 6. Relevant Files & Skills
- Gate: `scripts/check.sh` (6 to 10 minutes, ends with `corpus check`); web: `cd web && node --experimental-strip-types --test tests/*.test.ts` and `npx tsc --noEmit`.
- Run Python as `.venv/bin/python` with `PYTHONPATH=src`. Commit with `git commit -F -`, then `git fetch -q origin && git rev-list --left-right --count origin/main...HEAD && git push -q origin main`.
- Inspect first: `src/prophet_agent/runtime/contracts.py` (answer checks), `src/prophet_agent/forecast/drift.py`, `src/prophet_agent/api/stored_forecasts.py`,
  `web/src/components/DriftAlert.tsx`, `web/src/components/ActivityPanel.tsx`, `web/src/lib/drift.ts`.
- Docs: `docs/prophet/PASSK_RESULT_20261219.md`, `docs/prophet/judge_calibration/` (RUBRIC, LIVE_RESULT, JUDGE_CHOICE).
- Skills worth loading: `liam-skills:continuous-refine-loop` (journal in `.goal-loop/`, `loop_state.py`), `liam-skills:qa-tester`, `liam-skills:ask-before-deciding`.
