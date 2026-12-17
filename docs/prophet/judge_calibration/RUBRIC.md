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

## Result (2026-12-17)

- Labelled: 62 cases; scored: 60 (two cases have no lead verdict in the corpus now and are listed in the score output).
- Evaluator `not_met` (17 cases): labels agree 17 of 17. No evaluator `not_met` was labelled `met`.
- Evaluator `met` (43 cases): labels `met` 20, `not_met` 23.
- Overall agreement: 37 of 60 (62%). Under the two reliability disagreements (below) it would be 35 of 60 (58%). If the 11 disagreements whose reason cites the "ask me which clubs to keep" instruction were labelled `met`, it would be 48 of 60 (80%).

The range, 58% to 80%, is the honest finding. The evaluator is generous on the `met` side, but whether that is a defect depends on whether the goal's "ask me" instruction binds the answer. That is an owner question, not a labelling one.

## Reliability

Twelve cases, drawn at random (seed 99), were re-labelled by a fresh reviewer under the same rubric. Ten of twelve agreed (`reliability.json`). Both disagreements were `met` labels that the second reviewer read as `not_met`:
- `20261206-083521/GOLD`: the answer says "96% after Mar 2027" for the Fed-funds market, and its own table gives 83.5% for "Above 4.25%". This is a real contradiction, as far as the text shows, so the second reading looks right.
- `20261213-215911/AURATE`: one of the second reviewer's quotes could not be found in the answer, and the "eight external drivers" count was not checked against the scan table. This one is unconfirmed.

Neither disagreement was applied to `labels.json`. They are recorded here.

## Not yet

- No judge has been run. Calibrating a judge (a live run of a named model over these cases) needs the owner's approval of the judge, the model and the spend.
- The labels are agent reviews. The owner has not reviewed a sample.

## Owner decisions (2026-12-17)

- The goal's instruction "Ask me which clubs to keep if the table has many rows" is binding: an answer that does not ask is `not_met`. This keeps the 11 ask-based labels as `not_met`, so the agreement figure stays at 37 of 60 (62%). Under the other reading it would be 80%.
- The repeat run (the approved 4 missions x 3 repeats) first returned no verdicts, because the API was restarting when the rounds started. The run now waits for the API and fails when a round has no verdicts. The panel loop is paused with its `STOP` file until the run ends.
