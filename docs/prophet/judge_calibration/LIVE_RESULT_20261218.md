# Judge calibration: live run result (O1, 2026-12-18, all 60 on 2026-12-19)

## What was run

- Judge: `nvidia/nemotron-3-ultra-550b-a55b`, the first model in the goal loop's planner chain, pinned for the run.
- Prompt: the goal loop's own evaluator prompt and message builder (`goal._eval_messages`), the route the loop uses when it judges a drafted answer.
- Input: the goal, the completion criteria, the written answer, and the stored tool history recorded before the last lead verdict. The verdict and every evaluator step are cut, so the judge cannot read its own earlier verdict.
- Sample: all 60 labelled cases that have a lead verdict in the corpus (approved 2026-12-19). Two labelled cases have no lead verdict and are not scored.
- Cost: 60 calls, 0 errors. Estimated input 3.68 million tokens (characters / 3.5). The usage ledger does not attribute these calls to a mission, so the actual count is not separated from the panel runs.

## Result, all 60

| | Count |
| --- | --- |
| Agreement with labels | 15 of 60 (25%) |
| Live verdict `met` | 52 |
| Live verdict `not_met` | 8 |
| `met` on a `not_met`-labelled answer | 45 |
| `not_met` on a `met`-labelled answer | 0 |
| `met` on a `met`-labelled answer | 7 |
| Live verdict differs from the original evaluator | 13 of 60 |

For comparison, the original evaluator agrees with the labels on 24 of 60 (40%), per `RUBRIC.md`.

On these 60 cases the live judge is worse than the original evaluator, and it calls almost everything `met`. It never disagrees in the other direction.

## Why the judge misses the labelled failures

The labels turn on the answer text: same-point figures that contradict (a headline centre and a body centre for the same date), and a goal instruction the answer does not carry out. The judge's reasons describe the stored evidence instead. For example, on `20261215-213827/GOLD` and `20261213-095052/GOLD` it says the series was inspected and the ledger records the decisions, and it does not compare the headline figures with the body. On `20261214-102855/EPL` it says the simulation completed, and it does not address the instruction to ask which clubs to keep.

So the judge checks that the work happened, not that the written answer agrees with itself. The labellers were blind to the evidence and read only the answer. The two readings are different tasks, so part of the gap may be a mismatch of what each side is asked to judge. The labels are agent reviews under the rubric, not yours. Both points need your review before anyone reads a verdict from this.

## Superseded: the 10-case sample

The earlier 10-case result (7 of 10 live against 9 of 10 original, `LIVE_RESULT_20261218.md` prior version) was stratified by label and not representative. It is kept here for the record and should not be quoted as the judge's accuracy.

## Superseded: the answer-only route

The first live attempt sent the criteria and the answer with no stored evidence. The judge marked all five cases it reached `not_met`, most citing the empty evidence list. That route measures a different judge, so those records are kept apart in `data/judge_calibration/live_invalid_no_evidence/` and are not scored.

## Open

- The labels are agent reviews. The owner has not reviewed a sample. Until then, neither the labels nor the verdicts can be relied on.
- Whether the labels or the judge is right on the same-point and instruction cases is an owner decision. The rubric treats them as `not_met`, and the goal loop's evaluator does not.
- Any change to the evaluator prompt or its checks is a locked-decision change and needs your approval.
