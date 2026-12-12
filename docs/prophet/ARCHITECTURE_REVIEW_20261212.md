# Architecture review, 12 December 2026

What the system has become, why rounds keep failing in the same way, and what the architecture should be. Every figure below
was measured on 2026-12-12 from the code, the panel record (`data/panel_loop/rounds.jsonl`) or the stored missions; the method
is named with each one. Three read-only audits fed this review (runtime, HTTP API, web console); their full reports, scripts
and outputs were kept outside the repository. SharePoint was not consulted.

The planning folder that turns this review into buildable work is `docs/prophet/plan_20261212_architecture/`.

## 1. Verdict

The forecasting core is sound and getting better: the daily share of panel missions that end verified rose from 6 % (29
November) to 87 % (12 December). The way quality is enforced is what now costs the most. The answer is free text from end to
end; 107 deterministic checks, half of which read that text with regular expressions, decide whether it may leave; a model
evaluator judges the same answer again with overlapping authority; and neither the checks' verdicts nor the answers they judged
are kept. Each failing round therefore adds one more rule, tested against one hand-written sentence, and the next round finds
the next misreading. Of the 49 fixes logged since 10 December, 25 repaired a check that blocked a correct answer.

The highest-value change is not a rewrite. It is to stop losing the evidence (keep every panel mission and re-run every check
against all of them), then to move the answer's figures, ranges, probabilities and dates into a typed object that the checks
read as fields and the prose is rendered from, one claim family at a time.

## 2. Evidence

### 2.1 The panel record

| Day | Missions | Verified | Share | Median minutes | Most common failure |
|---|---|---|---|---|---|
| 2026-11-29 | 84 | 5 | 0.06 | 36 | blocked by a check (41) |
| 2026-12-01 | 144 | 80 | 0.56 | 40 | blocked by a check (38) |
| 2026-12-05 | 116 | 96 | 0.83 | 29 | blocked by a check (12) |
| 2026-12-08 | 44 | 24 | 0.55 | 82 | blocked by a check (14) |
| 2026-12-11 | 84 | 64 | 0.76 | 41 | blocked by a check (13) |
| 2026-12-12 | 76 | 66 | 0.87 | 44 | blocked by a check (7) |

Measured over 314 rounds (1,256 missions) in `rounds.jsonl`. "Blocked by a check" is the leading failure on 12 of 16 days
and tied on the first. Last 30 rounds by mission: AURATE 26/30, SPX 26/30, EPL 25/30, GOLD 24/30.

### 2.2 The shape of the code

| Measure | Value | Method |
|---|---|---|
| `runtime/goal.py`, `contracts.py`, `prediction_quality.py`, `grounding.py` | 16,773 lines; 2,257 on 2026-11-22 (7.4 times in three weeks) | `wc -l`, `git show` at the earlier date |
| `goal._run` | 776 lines, 23 return statements | AST |
| Function-level imports in `goal.py` | 86 | AST |
| Distinct check names / call sites | 107 / 208; 53 read the answer text | AST over `src/` |
| Regular-expression rewriters that edit the model's sentences | 23 check names, 15 functions (`MECHANICAL_FIXES`) | `goal.py` |
| Incident references in `runtime/*.py` ("Round 2026...", "Mission N") | 550, naming 187 distinct rounds | grep |
| Test files named or documented after a single round | 235 of 514 | grep |
| Tests that replay a real stored mission | 2 eval fixtures and 3 files reading 5 real histories | `tests/prophet_agent/evals`, grep |
| Modules in one import cycle once function-level imports count | 30, across nim, runtime, tools, research, settings | import graph |
| Live web console requests per second while one turn runs | about 5 (mission poll every 300 ms, notebook every 2 s, needs-you poll) | code read, `useNotebook.ts:25,31` |
| HTTP operations / with a declared response schema | 95 / 0 | OpenAPI document generated from the app |

### 2.3 What the fixes since 10 December were

Classification of the 49 fixes in `AGENT_PLATFORM_MISSION_18.md` since 2026-12-10:

| Class | Count | Example |
|---|---|---|
| A check blocked a correct answer (false positive) | 25 | `answer_total_withheld` repaired four times: rounds 155746, 194700, 062238, 140407 |
| The harness steered the agent | 16 | the base-case refusal of 04e5509; the sizing researcher of e9648a1 |
| A tool or data defect | 8 | octet-stream and `+csv` responses refused as "not text" (bf718bd, 4513fa4) |

23 of the 25 false positives were a regular expression misreading text a model wrote: 19 in the answer, 4 in free-text
citation fields of tool arguments. At least 23 of the 55 partial missions in those rounds had a false positive as a cause.

### 2.4 Re-running today's checks over stored answers

101 stored missions were re-checked with today's code (answer, prediction, horizon and evidence checks, and the figure check):

- 18 of 71 answers that ended verified on 5 and 6 December are now blocked by a check that already existed when they passed.
  Each is either a missed defect since fixed or a false positive since introduced; nothing in the suite can say which.
- The latest verified SPX answer (round 164932) fails the market-range check and the figure check on a sentence written by
  code (`market_block.py:129`), because that block is appended after the checks run (`goal.py:5624-5628`). Two pieces of code
  read the same stored market data and disagree, and nothing reads the text the person receives.
- The evidence is disappearing: the panel loop deletes each round when the next ends, 96 of the 101 stored answers are from
  two days, and the sandbox folders behind 52 verified answers are gone, so file-backed checks cannot be replayed.

### 2.5 Two failures today that show the pattern

- Round 160928 (GOLD): two correct rules, the scenario probability cap and the market-label check, refused alternately until
  the repeat rule stopped the mission. The refusal said "lower the weights"; lowering a market price breaks its label.
- Round 174739 (AURATE): the model evaluator refused "1.71% to 7.63%" because the pack holds 1.7119 and 7.6259, and refused
  driver sizes recorded "not quantified". The figure check accepts both roundings and "not quantified" is the recorded design.
  The evaluator contradicted two rules the deterministic layer owns, and the run reached the end of its steps.

## 3. Diagnosis

One pattern explains most of the cost. The agent's output is prose; the checks reverse-engineer facts from that prose; a second
judge (the model evaluator) re-judges the same facts in prose; code then reads the evaluator's prose to overrule it; and the
system keeps none of the verdicts or answers that would show whether a change helped. Specifically:

1. **No typed answer.** `EVAL_SCHEMA.answer` is a string of up to 4,000 characters (`goal.py:111-120`). Sub-agent findings
   are strings, claims are parsed from "CLAIM | value=..." lines although a typed `Claim` class exists (`claims.py:30-36`).
2. **Overlapping judges.** Four functions read the evaluator's reason with regular expressions and turn "not met" into "met"
   (`level_demand_misapplied`, `fundamentals_demand_misapplied`, `monthly_demand_misapplied`, `refusal_quotes_absent`). In the
   other direction the evaluator has accepted a fix no call made (rounds 103719, 150513).
3. **Verdicts are recomputed, not recorded.** Model decisions and tool results are ledger steps; gate verdicts, finish
   refusals, evaluator overrides and the compaction decision are recomputed by whatever code is running. A code change before
   a continue can make a stored mission end early or fail with "replay diverged" (12 mentions in docs, source and tests). The
   brief records prompt versions and the date, not the code or check-set version.
4. **The loop's exits are positional.** `_run` has 23 returns. After e890f7d six asymmetries remain where a fixable state on
   the last step ends partial (unsupported figures, an empty "met", answer-claim failures, a sub-agent's blocked "met"), and
   the decision to block again compares prose summaries.
5. **Fail-open checks.** `prediction_checks` turns any exception in its 37 checks into "no finding"
   (`prediction_quality.py:3696-3701`); 18 `except Exception` sites in `goal.py`. A crashed check passes silently. None crashed
   on the latest four missions; the problem is that nobody would know.
6. **Steering by accumulated notes.** 18 `note +=` sites build the planner's note each step; ten harness-written history kinds
   and many refusal messages add advice. Behaviour is the sum of nudges, and two nudges can trap the agent (round 160928).
7. **Coupling.** Checks import private tool internals (`fundamentals_tool._benchmarks`, `_findings`, `_pack_input`), so a
   tool's result shape changes a gate's verdict with no contract between them; four logged fixes were exactly that.

## 4. What best looks like

The target keeps every locked decision in `ARCHITECTURE.md` (own small durable loop, SQLite WAL ledger, NIM transport,
TimesFM licence gate, sandbox as guardrail) and the invariants in `CLAUDE.md`. It changes how an answer is represented and
judged.

```
api            HTTP v1, server-sent events, one error shape, idempotency keys, a per-install token
  |
runtime        a state machine with an explicit transition table; every gate verdict is a ledger step
  |
checks         pure functions of typed tool results and the typed answer; versioned as a set; pass, fail or check_error
  |
tools, forecast, research    produce typed results that match published schemas
  |
contracts      schemas only: tool results, the answer object, gate outcomes, work items, the plan schema
```

Imports point down only. Seven principles:

1. **The answer is data first.** An `Answer` object holds typed claims: a figure (value, unit, period, entity, kind:
   forecast | observed | source claim | synthetic, evidence reference), a range, a probability (source: market | model |
   judgement, with the step that produced it), a scenario set (by pack id), a date. Prose is rendered from the object; the
   model writes the connective sentences with slot references, and one check confirms the rendered text carries no number that
   is not a slot. A check compares fields with fields. The labels synthetic, real staging and measured become fields, so the
   console can show them on every figure.
2. **One authority per fact.** A check owns what it measures; its verdict is given to the evaluator as a settled fact. The
   evaluator judges only coverage and relevance and returns typed gaps (`kind`, `refers_to` a claim, check or criterion,
   `ask`). No code reads the evaluator's prose.
3. **Record every decision.** Gate verdicts are ledger steps (`gate:d0:i` with the check-set version and each outcome); the
   brief records the code sha and the check-set version; a continue on newer code keeps the recorded verdicts unless the
   person chooses to fork from the first gate that differs.
4. **The loop is a table.** States (planning, acting, judging, repairing, checkpoint, met, partial, stalled, waiting) and
   transitions are written once and tested once; "last step" and "out of calls" lead to the same checkpoint from every state.
5. **The agenda is typed.** Failed checks and evaluator gaps become work items, each with the call that closes it and the
   rule that owns the value; conflicting rules are resolved in the item, not in two refusal messages.
6. **Errors are states.** A check returns pass, fail or `check_error`; `check_error` is recorded and handled by a declared
   policy, never treated as a pass.
7. **Every change is measured against the corpus.** Every panel mission is kept (answer as checked, answer as delivered, tool
   results the checks read, gate verdicts, code sha). The offline gate re-runs the check set over the corpus against a
   reviewed expectations file, so a new false positive or a lost catch shows up before a round does.

## 5. Ranked recommendations

| Rank | Change | Why first | Size | Depends on |
|---|---|---|---|---|
| 1 | Keep a panel corpus and re-run all checks over it in the offline gate | It turns each fix from one sentence into a measured change across hundreds of real answers, and stops the evidence loss | small | nothing |
| 2 | Check the delivered text, not only the text before the code-written blocks | A verified SPX answer fails its own market block today | small | nothing |
| 3 | Give the evaluator the check verdicts as settled facts and typed gaps; retire the four prose overrides | Removes the class seen in rounds 160928 and 174739 | medium (prompt release, schema) | 1 for measurement |
| 4 | `check_error` instead of fail-open | Makes silent passes visible | small | nothing |
| 5 | Typed answer, first for ranges, totals, market and model probabilities, scenarios | These claim families caused most of the 25 false positives | large, done family by family | 1 |
| 6 | Record gate verdicts and the check-set version; pin on continue | Makes continues after a deploy safe and the record auditable | medium | 4 |
| 7 | Loop transition table; split `goal.py` by responsibility | Removes positional exits; makes the loop testable | large | 6 |
| 8 | Layered contracts package; checks stop importing tool internals | Lets a check be versioned and tested alone | medium | 5 |
| 9 | API v1: one error shape, idempotency keys on run creation, server-sent events, a per-install token for side-effecting routes | Ends the polling load; protects installs and model servers on a shared machine | medium | nothing |
| 10 | Console: a figure component carrying the provenance label, one thread component, an error boundary, streamed updates | Meets the labelling invariant in the UI; removes the stale hard-coded "about 9 minutes" | medium | 5 for labels, 9 for streaming |

What not to do: no big-bang rewrite of the loop (the ledger and replay must keep working for stored missions); no new regular
expression over answer prose unless the corpus shows its precision; no change to the 15 % bar or the locked judgement caps.

## 6. API and console findings in brief

API (verdict: ready with changes for a single user on loopback; not for a shared machine):

- No login and no owner on any record; the reset confirm phrase is returned by `GET /api/settings`.
- Installing software (including `curl | sh` scripts), pulling models and starting or stopping model servers need only access
  to the port. An empty `context_length` starts Ollama with the default context (`local_routes.py:107`).
- The write guard accepts any localhost origin or none; run creation has no idempotency key; errors come in four shapes and
  409 covers about twelve conditions; notebooks and datasets lists stop at 50; exports are built whole in memory.
- Strengths: a body-size cap on every route, DNS-rebinding protection, path-checked artifact downloads, allow-listed settings.
- Earlier defects: D1 to D6, D10 and D12 are fixed; D7 and D9 fixed with caveats; D11 half fixed (the server pages, the
  client reads only the first 200); D8 (whole-notebook poll every 2 s) is open.

Console (type check passes; render-safety scan clean over 64 files):

- No figure carries the synthetic, real staging or measured label; the chart labels history "Your data" whatever its source,
  without a time axis or units. `Turn.tsx:37` hard-codes "a median of about 9 minutes, and up to about 29 minutes"; the panel
  median is now 30 to 45 minutes.
- About five requests a second per tab while a turn runs, continuing in hidden tabs; a deleted run is polled every 4 s.
- No top-level error boundary, so a rendering error in one answer blanks the console; five dialogs do not trap focus; the
  quick-answer switch shows one state and announces the other.

## 7. Decisions for the owner

1. The order of the first phase (recommended: corpus and delivered-text check, then evaluator authority, then the typed
   answer for ranges and probabilities).
2. Where the corpus lives and how long it is kept (recommended: `data/panel_corpus/`, git-ignored, compressed, every round,
   no expiry while the disk allows; a small reviewed subset promoted to `tests/prophet_agent/evals/fixtures`).
3. Whether the evaluator change is released as a new evaluator prompt version measured on the corpus before the panel uses it.
4. Whether the API is to be safe on a shared machine (per-install token) or stays single-user on loopback.
