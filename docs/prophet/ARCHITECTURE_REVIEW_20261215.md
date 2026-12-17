# Architecture review: Prophet, 2026-12-15

Scope: how the system is built and where it should change next. Measured from the code on `main` (commit of this file's
parent), read against `ai-dev-skills` (system invariants, contract-first, evaluation loop). Not a performance test, and not a
full read of every module. Line counts include comments and blank lines.

## 1. What the codebase is

| Area | Lines | Notes |
| --- | --- | --- |
| `src/prophet_agent` total | 77,255 across 202 files | |
| `runtime/` | 23,285 | goal loop, contracts, quality checks, store |
| `runtime/goal.py` | 5,989 | 212 definitions; 69 used nowhere else |
| `runtime/contracts.py` | 4,922 | 181 definitions; checks |
| `runtime/prediction_quality.py` | 4,378 | 162 definitions; checks |
| `forecast/`, `tools/`, `sandbox/`, `research/` | 9.8k, 9.5k, 7.6k, 6.6k | |
| `api/` | 5,071 | `app.py` 1,267 lines, 86 routes; `service.py` 1,049 lines, 60 methods |
| `web/src` | 12,915 | `App.tsx` 890 lines; `SettingsModal.tsx` 1,081; `Turn.tsx` 981 |
| `tests/` | 62,102 | |

## 2. What holds (keep these)

- **Authoritative state is durable and local.** SQLite in WAL mode holds the event log, the step ledger and the tool-call ledger
  with idempotency keys (`ARCHITECTURE.md` §1). Replay reads the ledger and never re-asks the model for a completed step.
- **Prompts are releases, pinned in one table.** `prompts/__init__.py` sets the current version of each role, and the ledger records
  the version id and a hash at the start of every mission. Keeping 75 prompt files is correct: a stored mission replays under the
  prompt it ran with. This meets the contract-first "release IDs on persisted outputs" rule.
- **Figures are written by code.** The accuracy paragraph, the outside-context removal and the state card are computed from stored
  results (`ARCHITECTURE.md` §12, items 3 and 4). This meets the "never authoritative: prior model answer prose" rule.
- **No layer leaks.** Nothing below the API imports `prophet_agent.api`. The API is the only place that depends on the runtime from
  outside.
- **The API is local by design.** It binds to `127.0.0.1` with a host allow-list and no CORS. That fits a single-user R&D tool
  with no login. Re-check this if the app is ever exposed beyond loopback.
- **The web is typed.** Three `any` uses in `web/src`.
- **Measurement exists.** The corpus harness re-checks stored missions and records expectations, and the offline gate runs on every
  commit (4,992 tests at the last run).

## 3. What does not hold (ranked by impact)

### 3.1 The evaluation loop does not measure variance (highest impact)

`evaluation-loop.md` asks for critical scenarios run several times, with pass rate and variance per slice. The corpus records one
run per mission per round, and every check is deterministic over that one run. The G2 measurement (2026-12-15) showed the cost of
this: within-pass spread is at most 0.05 on probability at temperature 0.2, which is a floor, and fresh judgement disagreed with
two stored probabilities by far more than that. Without repeated runs the system cannot say how much a delivered number would move
on a second try.

**Change:** add a repeat tier to the corpus: for a fixed sample of missions, run N repeats (3 to 5) per round and record the pass rate
and spread of each blocking check and each headline figure. Gate on the spread, not on one run.

### 3.2 Blocking failures can become the baseline

`corpus_check --add-new` records whatever verdict a mission gets, including `blocking` failures. The 2026-12-15 review recorded three
AURATE rounds with blocking checks as expected, because the pattern is already in 79 AURATE entries. The gate then passes those
rounds forever, so a known-bad answer stops being a regression. `evaluation-loop.md` says safety failures always prevent promotion.

**Change:** give each blocking check an explicit state: `pass`, `fail`, or `waived` with a reason, an owner and an expiry date. A
mission with an unwaived blocking failure fails the corpus gate, so it cannot be recorded silently. Keep the expectations file as the
change detector, and move the quality bar into the waiver record.

### 3.3 `goal.py` mixes four concerns in one 6,000-line module

212 definitions. 69 are used nowhere else, so most of the size is internal. It also imports report rendering (`league_table`,
`market_block`, `monthly_path`, `scan_table`), and it has 51 lazy imports inside function bodies, which usually means import cycles are
being worked around rather than removed.

The four concerns: (a) the loop core, meaning plan, act, evaluate, budgets and replay; (b) harness policy, meaning `_harness_plan`,
stall detection and delegation; (c) answer assembly, meaning the composer inputs, the accuracy paragraph and outside-context
removal; (d) domain rendering, meaning the league, market and scan tables.

**Change, in order of safety:** move (d) first, since the boundary is clear and the rendering functions have no loop state; then (c);
then (b), which needs the stall and delegation tests to be the spec. Leave (a) in place last. Each move should be a commit with the
corpus check unchanged, which proves no behaviour moved.

### 3.4 Answer claims are booleans, not typed states

`ai-dev-skills/system-invariants.md` forbids boolean sufficiency: every claim must resolve to `supported`, `conflicted`, `missing`,
`inaccessible`, `stale` or `degraded`. The checks in `contracts.py` return pass or fail. For example, `answer_causes_cited` fails
when one cause has no source, but it does not say which cause is supported and which is missing.

**Change:** keep the check functions, but have each claim-level check return a typed state per claim, and let the answer's status be
the worst state among its claims. This also gives the waiver in 3.2 a precise target.

### 3.5 108 distinct checks with no registry

The check names live across `contracts.py` and `prediction_quality.py` as string literals. There is no list of which checks are
blocking, which are warnings, which have ever fired, or which have been retired. Contract-first asks for one canonical source.

**Change:** a check registry (id, severity, owner, the rule it enforces, and the date it last fired in the corpus). A check that has
never fired in 300 missions is a candidate for retirement, and a check that always fires is a candidate for a fix in the planner or
composer instead.

### 3.6 Ablations are not declared for the answer pipeline

`evaluation-loop.md` asks for ablation arms to be declared before a change, for retrieval and context systems. The search evaluation
(`SEARCH_QUALITY_EVAL_SCOPE.md`) does this. A search of `docs/prophet/` found no declared arms for the recent planner and composer
releases (planner.v20 onward, composer.v6 onward). If the arms exist elsewhere, this finding falls away. Without them, the prompt history
cannot say which rule moved which number.

**Change:** for each new planner or composer release, declare the arm it changes against the previous release, and run the corpus on
both. Record the result next to the release id.

### 3.7 API and web sizes (lower impact, mechanical)

- `api/app.py` (1,267 lines, 86 routes) should be split into routers per domain: missions, artifacts, notebooks, quick answers,
  settings. The route handlers are thin over `service.py`, so this is a move, not a redesign.
- `web/src/App.tsx` (890 lines, 35 state and effect hooks) orchestrates most of the app. Move server state into one query layer and
  feature state into the components that use it. `SettingsModal.tsx` (1,081 lines) and `Turn.tsx` (981 lines) are the next split.
- Neither is a risk to correctness today. Both slow every change, and 3.3 and 3.5 will touch the same code.

## 4. Recommended order

1. **Corpus repeats and variance (3.1).** This is the measurement the system is missing, and G2 has already shown why it matters. No
   product change is needed to start it. It needs the spend and frequency decision (the same one as judgement direction C).
2. **Waiver states for blocking checks (3.2).** Small change, and it stops a regression from being recorded as the baseline. It needs
   the owner to say who can waive and how long a waiver lasts.
3. **Split `goal.py`, starting with rendering out (3.3).** Each step is protected by the unchanged corpus.
4. **Check registry (3.5), then typed claim states (3.4).** The registry is the prerequisite for typed states, because it names the
   claims.
5. **Declared ablations per release (3.6).** Apply to the next planner or composer release.
6. **API routers and web splits (3.7).** Do alongside other work in those files, not as a batch.

## 5. What this review does not decide

- Whether the forecast beats its baseline. `CLAUDE.md` says the 15% bar is not met on the synthetic twin, and this review does not
  move it. Step 1 is what would show whether a change moves it.
- Whether prompts are stored in the ledger, which the planner-step replay needs. That stays an owner decision.
- Whether the panel loop's rounds are reviewed unattended. The owner chose manual review.

## 6. Limits of this review

- Coupling counts from a text search include tests, so they are rough. The 69 unused definitions are a fair signal, not a count of
  real dependencies.
- Line counts are not a measure of quality. They point at where to look.
- `ai-dev-skills` was applied to the sub-documents on invariants, contracts and evaluation. Its runtime-orchestration and
  failure-degradation documents were not read in full for this review.

## 7. Built since this review (2026-12-15)

- **3.2 waivers, built.** `tests/prophet_agent/corpus_waivers.json` holds one waiver per mission and check, with a reason, a
  provenance (`owner` or `seed`) and a date. An unwaived blocking check fails the corpus gate. Waivers do not expire (owner decision:
  owner only, no lasting limit). `corpus_check --waive MISSION CHECK --reason "..."` records an owner waiver and refuses without a reason.
- **Seeded:** 453 existing blocking verdicts across 126 missions are waived with `by: seed`. These were recorded as observed and not
  individually reviewed. The gate passes today, and any new blocking verdict fails until it is waived by name. The seeds are a list
  to review, led by `driver_transmission` (106 missions), which is a quality finding in its own right.

## 8. Variance measured (2026-12-15): 4 missions x 3 repeats

**Measured, not synthetic.** Live panel runs of the same four goals, three times each, with `scripts/variance_repeats.py --live`
(commits 892a72f to bd619d4; check set 71ec48a223ff). The owner chose the size, then confirmed the run after seeing that a repeat is
a full mission of about 300 planner decisions. The sample is 4, not 5: the owner excluded the two unemployment missions on 2026-12-03.

| Mission | Stored status (r1, r2, r3) | Blocking checks (r1 / r2 / r3) | Clean runs | Minutes (r1, r2, r3) |
|---|---|---|---|---|
| GOLD | met, met, met | none / none / none | 3 of 3 | 32, 40, 37 |
| SPX | met, met, met | none / none / none | 3 of 3 | 54, 153, 41 |
| AURATE | partial, met, partial | answer_causes_cited, answer_measures_match, driver_transmission / none / answer_causes_cited, driver_transmission | 1 of 3 | 40, 33, 65 |
| EPL | met, met, partial | answer_team_probability / none / driver_transmission | 1 of 3 | 21, 38, 124 |

What it says:

- **A single run does not tell you the answer's quality for AURATE or EPL.** The same goal gave a clean answer once and a blocked one in
  the other runs, and EPL's failing check was a different one each time. Gating on one run per round, as the corpus does, passes or fails
  those missions by chance. GOLD and SPX were stable over three repeats; three is too few to call them reliable.
- **`driver_transmission` is not only an old-round backlog.** It blocked 3 of the 12 new runs (AURATE twice, EPL once), which fits the
  finding in the seed list that the model writes "not quantified in source" for drivers and the check counts that as a failure.
- **Wall time varies as much as quality.** SPX took 41 to 153 minutes and EPL 21 to 124 for the same goal.

Caveats, so the table is not over-read:

- Three repeats per mission is a small sample. It shows that spread exists and roughly how much; it gives no pass rate to a decimal.
- The check measured is the corpus check's blocking set and the stored status. Headline figures (the forecast's centre and range) are
  not measured; that needs a figure-extraction step this tier does not have.
- The repeats ran alongside the panel loop, which shares the API server. Contention may explain some of the slow runs. The loop was
  blocked from about 11:40 to 13:28 while a repeat was running (it skips a round while any `research_panel.py` exists), which is a
  cost of running alongside it.
- The repeats were kept in `data/variance/corpus`, not the panel corpus, so nothing here changes the corpus expectations.

### Gate on spread (owner decision, 2026-12-15)

The owner chose to gate on spread, not only record it. Built as a comparison that spends nothing:

- `tests/prophet_agent/variance_baseline.json` holds the measured run's clean runs and blocking checks per mission (AURATE 1 of 3, EPL 1 of 3,
  GOLD 3 of 3, SPX 3 of 3).
- `scripts/variance_repeats.py --compare SUMMARY` holds a new repeat summary to it and exits 1 on failure: fewer clean runs than the
  baseline, a blocking check the baseline never saw for that mission, too few repeats, or a repeat with no verdict.
- Setting or raising the baseline is an owner act (`variance_gate.baseline_from`); a lower bar is never set by a failing run.

Owner decision (2026-12-17): repeats run before each prompt or planner release only, and that release is gated on the spread.
Nothing runs on a schedule (a summary costs about 12 full missions). The offline gate checks only that the baseline exists and is
well formed.

### pass^k estimate (2026-12-17)

`variance_gate.pass_hat_k` gives the chance that k runs drawn from a mission's repeats are all clean, as C(clean, k) / C(runs, k).
The repeat summary reports it per mission with `k` (default: the number of repeats). It measures the corpus blocking checks, not
the agent's task success. Built and tested offline; the first paid measurement is the approved 4 missions x 3 repeats (not yet run).

