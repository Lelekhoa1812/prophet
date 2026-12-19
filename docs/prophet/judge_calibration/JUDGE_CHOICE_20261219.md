# Judge choice and calibration: recommendation (2026-12-19, no spend)

Status: a recommendation for the owner. Nothing here changes the evaluator, a locked decision, or any paid call.

## What the evidence says

- The live judge (`nvidia/nemotron-3-ultra-550b-a55b`, evidence route, all 60 labelled cases) agrees with the labels on 15 of 60 (25%). The original evaluator agrees on 24 of 60 (40%). See `LIVE_RESULT_20261218.md`.
- The live judge calls 52 of 60 answers `met`. Its reasons check that the stored work ran, not the written answer. The labels turn on the written answer.
- The rubric counts 25 of the 60 as same-point or specific-claim contradictions, and 11 as ask-rule cases (`RUBRIC.md`, re-check of 2026-12-18).

So the problem is not mainly which model is the judge. It is that the failures sit in the answer text, and the judge was given evidence that makes the answer look complete.

## Recommendation

1. **Do not calibrate a different LLM judge yet.** Swapping the model would spend tokens to learn the same thing. The labels themselves are agent reviews, and you have not reviewed a sample, so a new judge would be scored against unreviewed labels.
2. **Make the same-point check deterministic where the figures are numbers.** A headline figure and a body figure for the same date and series are a comparison of two numbers. A code check can do that exactly, and it needs no judge. It would sit beside `check_ledger_answer` and `_scan_contradictions` in `runtime/contracts.py`, which already check answers against saved evidence.
3. **Keep the LLM judge for the cases code cannot decide.** Ask-rule compliance and prose claims still need a reader. For those, judge the answer text alone, with the evidence shown as context but not as proof of the answer.
4. **Decide materiality first.** The rubric says rounding-level differences (a few cents, about 0.02 percentage points) are open. A deterministic check needs a threshold, so the owner decides it before any code is written.

## Strongest objection

A deterministic check misses contradictions written in prose, such as "rises" against "falls", and it will flag harmless rounding if the threshold is wrong. An LLM judge can read prose; the live run shows it does not read the answer closely enough to use. Both approaches need the owner's labelled sample before either is trusted. I have not measured the deterministic check, so its recall is unknown.

## What needs the owner

- The materiality threshold for same-point figures (see the question asked this turn).
- Whether to review a sample of the 45 disagreements at `data/judge_calibration/review_disagreements.md`. This decides whether the labels are ground truth.
- Any change to the evaluator prompt or its checks. That is a locked decision.
