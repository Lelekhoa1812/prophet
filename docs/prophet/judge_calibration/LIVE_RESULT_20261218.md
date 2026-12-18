# Judge calibration: live run result (O1, 2026-12-18)

## What was run

- Judge: `nvidia/nemotron-3-ultra-550b-a55b`, the first model in the goal loop's planner chain, pinned for the run.
- Prompt: the goal loop's own evaluator prompt and message builder (`goal._eval_messages`), the route the loop uses when it judges a drafted answer.
- Input: the goal, the completion criteria, the written answer, and the stored tool history recorded before the last lead verdict. The verdict and every evaluator step are cut, so the judge cannot read its own earlier verdict.
- Sample: 10 labelled cases, seed 99, stratified by label (5 labelled `met`, 5 labelled `not_met`).
- Cost: 10 calls. Estimated input about 640,000 tokens (characters / 3.5). The ledger does not attribute these calls to a mission, so the actual count is not separated from the panel runs.

## Result

| | Live judge | Original evaluator (same 10 cases) |
| --- | --- | --- |
| Agreement with labels | 7 of 10 | 9 of 10 |
| `met` on a `not_met`-labelled answer | 3 | 1 |
| `not_met` on a `met`-labelled answer | 0 | 0 |

The three live disagreements are `met` calls on answers labelled `not_met`: `20261206-025752/GOLD`, `20261213-074406/GOLD` and `20261217-084729/AURATE`. The live judge changed the original `not_met` to `met` on `20261206-025752/GOLD` and `20261217-084729/AURATE`.

## What this does and does not show

- Ten cases is too few to rate the judge. The 95% Wilson interval on 7 of 10 runs from about 40% to 89%.
- The sample is stratified by label, not drawn from the evaluator's own calls. Of the 60 labelled cases, 38 are `met` calls the labellers marked `not_met`. This sample has five `met`-labelled cases, so it under-represents that failure mode. It cannot estimate the evaluator's overall agreement, which is 24 of 60 (40%).
- On this sample, the live judge is not better than the original evaluator, and it is worse on two of ten cases.
- The labels are agent reviews under the rubric. They are not the owner's labels.

## Superseded run

The first live attempt sent criteria and the answer with no stored evidence. The judge marked all five cases it reached `not_met`, most citing the empty evidence list. That route measures a different judge, so those records are kept apart in `data/judge_calibration/live_invalid_no_evidence/` and are not scored.

## Open

- A calibration that can rate the judge needs all 60 labelled cases on the evidence route, about 3.8 million estimated input tokens. This needs a new approval.
- The labels should be checked by the owner on a sample before any judge is trusted.
