# Fallback comparison, 29 December 2026: GLM 5.3 Flash against nemotron 120B

Status: evidence for an owner decision. Not a change to `NIM_DEFAULT_CHAIN`, which stays as it is until the owner decides.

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
