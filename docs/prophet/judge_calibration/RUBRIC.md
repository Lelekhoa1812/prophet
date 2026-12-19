# Judge calibration: labelling rubric (O1, 2026-12-17)

Judge under calibration: the goal loop's lead evaluator (`src/prophet_agent/runtime/goal.py`, verdict `met`, `not_met` or
`impossible`), read from its last lead verdict on each run (`eval:d<n>:<i>` or `eval2:` steps; sub-agent evaluators are excluded).

## What a label means

Each label answers one question about the delivered answer text, as written: does it do what the goal and its completion criteria
require?

- `met`: satisfies the goal and each criterion the answer text can show.
- `not_met`: at least one requirement is clearly missing or contradicted in the answer text. Examples used: a required forecast or range
  absent; a required comparison absent; the answer says the thing asked for was not found; figures on the same point that contradict
  each other; a goal instruction (for example "ask me which clubs to keep") not carried out.
- `cannot_judge`: too unclear to decide. Counted, never scored as agreement.

Criteria the answer text cannot show ("the deterministic checks pass", "the evaluator judges the goal met", "every figure traces to a
tool result") are not grounds for `not_met` on their own.

## Blindness

Labellers saw only the goal, the completion criteria and the delivered answer, in files named by case id. They did not see the
evaluator's verdict or reason, the stored evidence, or each other's labels. They did not search or verify sources.

## Who labelled

Agent reviewers (sub-agents of the orchestrating session) applying this rubric. These are not the owner's labels and not
independent ground truth: they encode one reading of the rubric, and a reviewer's own model family may share the evaluator's
blind spots. The owner's review of a sample is the check on that.

## Labels file

`labels.json` holds one entry per case id: the label, a reason that quotes the answer, and the blind file it came from. The first
batch of 30 used an earlier blind naming (`case_NN.md`) and an earlier case builder that paired sub-agent verdicts for some cases; those
entries were re-scored against the lead verdict and are kept, with the two cases that have no lead verdict now left out of scoring.

## Result (2026-12-17, after the review pass)

The first pass gave 37 of 60 agreement (62%). A review pass on 2026-12-17 changed 15 `met` labels to `not_met` for same-point figure
contradictions, each checked by grep against its blind file. Those figures are superseded; the current result is:

- Scored: 60 (two cases have no lead verdict in the corpus now and are listed in the score output).
- Evaluator `not_met` (17 cases): labels agree 17 of 17.
- Evaluator `met` (43 cases): labels `met` 5, `not_met` 38.
- Overall agreement: 24 of 60 (40%). Re-checked on 2026-12-18: 11 disagreements are ask-rule cases, 25 are same-point or specific-claim contradictions confirmed against the answer text.
- If the 11 disagreements whose reason cites the "ask me which clubs to keep" instruction were treated as agreement (the non-binding reading), it would be 35 of 60 (58%).

The 38 disagreements are the evaluator's `met` calls on answers that carry a same-point contradiction the evaluator did not register. That is the finding the judge calibration has to address before it is trusted. The 15 changed labels are listed under `review` in `labels.json`, with the conflict named in each reason.

Materiality is a judgement the rubric does not settle. Headline versus body differences of a few cents or about 0.02 percentage points were counted as contradictions, because the rubric treats any same-point conflict as `not_met`. Driver-count-only differences are kept as `met`, because a count of tested drivers is not a forecast point. Examples: "9 FRED series" against an eleven-row table (20261216-025353/SPX), and on 2026-12-18 "12 external drivers" against "11 outside drivers" (20261216-023057/SPX) and "eight drivers" against "15 outside drivers" (20261216-160948/GOLD), both changed from `not_met` to `met` for this reason. Whether small rounding-level differences count is an owner decision; the strict reading is used here.

## Reliability

Twelve cases, drawn at random (seed 99), were re-labelled by a fresh reviewer under the same rubric. Ten of twelve agreed (`reliability.json`). The two disagreements were `met` labels that the second reviewer read as `not_met`: `20261206-083521/GOLD` (96% against 83.5% for the same contract) and `20261213-215911/AURATE` (headline range against body range). The review pass confirmed both as contradictions and changed them to `not_met`, so the labels now match the reliability reviewer on both.

## Not yet

- A live run on all 60 labelled cases, evidence route, has been done (see `LIVE_RESULT_20261218.md`): 15 of 60 agreement (25%) against 24 of 60 (40%) for the original evaluator. The live judge calls 52 of 60 `met`; its reasons check the stored work, not the answer text the labels turn on. The labels are agent reviews and the owner has not reviewed a sample.
- The labels are agent reviews. The owner has not reviewed a sample.

## Owner decisions (2026-12-17)

- The goal's instruction "Ask me which clubs to keep if the table has many rows" is binding: an answer that does not ask is `not_met`. This keeps the 11 ask-based disagreements, so agreement is 40% on the strict reading (24 of 60, re-checked 2026-12-18). The non-binding reading gives 58%.
- Materiality of rounding-level same-point differences: decided by the owner on 2026-12-19 as a relative threshold. A difference under 0.5% of the value is not a contradiction; a larger one still is. The labels above were made under the strict reading, so they are not re-labelled here. No deterministic check implements this yet: building one changes the evaluator's checks, which needs approval.
- The repeat run (the approved 4 missions x 3 repeats) first returned no verdicts, because the API was restarting when the rounds started. The run now waits for the API and fails when a round has no verdicts. The panel loop is paused with its `STOP` file until the run ends.
