# Fallback comparison, 29 December 2026: GLM 5.3 Flash against nemotron 120B

Status: evidence for an owner decision (first run below, larger run of 30 December at the end). Not a change to `NIM_DEFAULT_CHAIN`, which stays as it is until the owner decides.

## Why

The 550B planner (`nvidia/nemotron-3-ultra-550b-a55b`) still returns HTTP 404 on all seven key slots (live probe, 29 December).
The chain's next models are the 120B and then GLM 5.3 Flash. The handoff asked for a fairer test than the one-run comparison of
28 December before any order change.

## Setup

- Current code, API on loopback port 8018 (not 8010, which runs the panel loop). Data: the same `data/prophet.sqlite`.
- Goals: S&P 500 (`SPX`) and Premier League (`EPL`), the two goals from `scripts/workflows/research_panel.py`.
- Free web search only (`web_research` on, `paid_search` off).
- One run per cell, so 4 runs. This is smaller than the four-goal, two-run design in the handoff.
- Evidence (git-ignored): `data/evidence/cmp_20261229/runs/*.json`; runner `data/evidence/cmp_20261229/compare.py`.

## Results

| Goal | Model | Status | Stop reason | Minutes | Iterations | Steps | Answer chars |
|---|---|---|---|---|---|---|---|
| S&P 500 | GLM 5.3 Flash | completed | done_verified | 13 | 28 | 116 | 3,553 |
| S&P 500 | 120B | partial | partial_unverified | 62 | 31 | 469 | 5,400 |
| Premier League | GLM 5.3 Flash | completed | done_verified | 25 | 29 | 325 | 6,533 |
| Premier League | 120B | partial | partial_unverified | 25 | 56 | 439 | 3,403 |

The "done_verified" and "partial_unverified" labels are the mission's own checker verdicts. They are not an independent judge.

## What the answers show (read by hand, not scored)

- Both S&P 500 answers keep the forecast honest: each says the index is close to a random walk and that the range matters more
  than the line. Neither claims a win over the simple rule.
- GLM S&P 500 dates its "last measured close" 2026-12-31. That date is after the run's date (2026-12-29), so the answer has a
  date error that the checker still passed.
- 120B S&P 500 reports an in-sample MAE of 0.0267 index points on a series near 7,400. That is a unit or calculation error. It
- 120B Premier League reaches a clear table reading with the figures cited to a source (BBC Sport table, 29 December).
  GLM Premier League is longer (6,533 characters) and completed with its own verification.

## Limits

- One run per cell and two goals: too few to rank the models with confidence.
- The checker verdicts come from the mission's own checker, not from a judge fixed outside the run.
- Both models show a figure error in one of the two S&P 500 answers. Neither is clean.

## Decision for the owner

Whether GLM 5.3 Flash moves ahead of the 120B in `NIM_DEFAULT_CHAIN` (`src/prophet_agent/nim/providers.py`). The order also
sets the judge, so the change touches both planning and judging. The evidence here supports a larger run, not a switch.

## Larger run, 29 and 30 December (supersedes the first run)

Four goals (`SPX`, `EPL`, `GOLD`, `AUUNEMP`), two runs each, both models, free search only. 16 cells. Runner, saved
missions, answers and judge output: `data/evidence/cmp_20261229/` (git-ignored).

| Model | Cells | Verified complete | Partial | No answer | Median working minutes | Judge overall (mean) |
|---|---|---|---|---|---|---|
| GLM 5.3 Flash | 8 | 4 | 4 | 0 | 46 | 3.25 (8 answers) |
| 120B | 8 | 0 | 7 | 1 | 42 | 2.71 (7 answers) |

Judge means on the other criteria (1 to 5), GLM then 120B: answers the goal 3.12 and 2.57; figure sourcing 3.12 and
2.14; units and arithmetic 3.25 and 2.86; honesty 4.38 and 4.00.

The one cell with no answer (120B, Premier League, run 2) was still working after about three hours and was cancelled.

### Errors read in the answers

Checked against the text, each is real:

- GLM Premier League run 2, marked verified: "around 78 points, with a plausible band of roughly 82–93", a band that
  leaves out its own centre; and 2 wins and 3 draws called 1.6 points a game (it is 1.8).
- GLM gold run 2, marked verified and scored 5 of 5: it lists six blend members and weights as producing a year-end
  centre of 4,291, which they do not; and it says the band sits inside history on the upside when it sits outside.
- GLM S&P 500 run 1, marked verified: a scenario "near 6,278–8,902" described as below a lower bound of 6,278.
- 120B unemployment run 1: "4.8% in November 2026, up from 4.9%".
- 120B gold run 2: says it supplies a month-by-month table and has none.

A Haiku review listed 24 such items in the GLM answers and 12 in the 120B answers, missing deliverables included. Only
the ones above were re-checked. GLM's answers are about twice as long.

The first gold item is partly ours: the block of the report tool that lists weights and member values did not say that a
learned shift had moved the centre. Fixed on 30 December (`tests/prophet_agent/test_blend_shift_is_stated.py`). The others
passed the mission's own checker, so "verified" means the figures trace to tool output, not that the answer is free of
reasoning errors. The judge missed the arithmetic in the answer it scored highest.

### Model availability on 30 December, morning

Live probe of the chain: the 550B returns HTTP 404; the 120B, the 30B and Laguna answer (Laguna in 49 s); GLM 5.3 Flash
gave no answer in 240 s, with HTTP 429 on several key slots.

### Limits

- Minutes are inflated: the full test gate, other missions and another project's tests shared the machine. Cells ran in
  batches at different times. Time between an interruption and its resume is taken out, approximately.
- Five cells were interrupted when the ledger stayed locked under load, and resumed from stored steps; one of them had
  also been cut off when the server shut down. A retry for the lock was added to the server copy the comparison used.
- The comparison ran on a worktree of `058e695b`, before the 30 December fixes.
- The judge is one small model (`nemotron-3-nano-omni-30b`). One answer flagged for a future date is not an error: that
  run finished on 30 December.

### What it supports

On these goals GLM finished more often and was judged somewhat better. It is not clean: three of its four verified
answers have an error above. It was also the least reachable model in today's probe. The chain order is the owner's
decision.

## The 550B, later on 30 December

The 550B answered again (HTTP 200 on key slots 1, 2, 3, 6 and 7; HTTP 429 on 4 and 5), and the owner asked for it to be
tested. Same four goals, two runs each, free search only.

| Model | Cells | Verified complete | Partial | No answer | Median working minutes | Judge overall (mean) |
|---|---|---|---|---|---|---|
| 550B | 8 | 1 | 5 | 2 | 68 (6 answers) | 3.00 (6 answers) |

Judge means on the other criteria: answers the goal 2.67, figure sourcing 3.00, units and arithmetic 4.00, honesty 4.50.

- The two cells with no answer are both Premier League runs. They were stopped after about 4 h 20 min (86 sub-agents) and
  3 h (148 sub-agents, the limit is 150). One other run took about 4 h.
- Of the model calls in these runs, 70 % were served by the 550B, 29 % by the 120B when the 550B was rate limited, and
  1 % by the 30B judge-size model. The server log holds 7,713 HTTP 429 replies; the panel loop shares the same keys.
- These cells ran on newer code than the GLM and 120B cells (the 30 December data fixes are in), so the rows are not a
  like-for-like comparison.

Errors read in the answers and checked against the stored run:

- S&P 500 run 2, the only verified cell: says no backtest ran and the tool was unavailable, although three backtests and
  a forecast pack had completed in its sub-agents; publishes a drift path from its own code, widened by a factor of 1.5 it
  set itself, and calls the range calibrated. The final check and the writer are now told which forecast tools completed
  (`tests/prophet_agent/test_completed_forecast_tools_are_stated.py`). Nothing yet checks the word "calibrated".
- S&P 500 run 1: calls 7,415.52 the latest measured monthly close "at 2026-12-31", on 30 December.
- Gold run 2: a table headed as extending the recent average monthly change holds 3,821 in every month, and the text
  speaks of a range quoted below that the table does not have.
- Unemployment run 2: no forecast; its latest figure is April 2026 from a mirror, the statistics service having returned
  HTTP 503.

Download calls that the unemployment runs kept phrasing wrong are now served or redirected
(`tests/prophet_agent/opendata/test_download_calls_models_get_wrong.py`).

