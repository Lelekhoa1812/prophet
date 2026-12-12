# Requirements

### CAP-01: Keep every panel mission
The system shall keep, for every panel mission, the answer as checked, the answer as delivered, the tool results the checks read, the gate verdicts and the code sha, after the panel loop cleans the round.
Limit: kept compressed outside the repository; the keys are never stored.

### CAP-02: Re-run the checks over the corpus
The system shall re-run the current check set over every kept mission in the offline gate and compare each verdict with a reviewed expectations file.
Limit: a verdict that changes fails the gate until the expectations file is updated by a reviewed change.

### CAP-03: Check the delivered text
The system shall run the answer checks on the text the person receives, including the blocks written by code.

### CAP-04: Report a check that fails to run
The system shall record a check that raises as check_error with the exception class, and shall not treat it as a pass.

### CAP-05: One authority per fact
The system shall give the evaluator each check's verdict as a settled fact and shall accept from the evaluator only typed gaps that refer to a claim, a check or a criterion.
Limit: no code reads the evaluator's free-text reason to change its verdict.

### CAP-06: Typed claims
The system shall represent ranges, totals, probabilities with their source, scenario sets and figure provenance as typed fields of the answer, and shall render the prose from them.

### CAP-07: Recorded gate verdicts
The system shall store each gate verdict as a ledger step with the check-set version, and shall replay the recorded verdict when a stored mission continues on newer code.

### CAP-08: Provenance on screen
The system shall show on every figure in the console whether it is a forecast, observed, a source claim or synthetic.

### CAP-09: Streamed run updates
The system shall push run progress to the console as server-sent events and shall fall back to polling no faster than once every 5 seconds.
