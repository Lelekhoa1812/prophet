# Epic: Evaluator judges only what no check covers

Covers: CAP-05

## Story S-eval-1: Pin each check verdict in the evaluator's input
Status: built
Verify: on the stored AURATE mission of round 20261212-174739, the evaluator input lists the figure check's pass for 1.71% and 7.63% as settled, and a replay with the new prompt does not refuse on rounding.

## Story S-eval-2: Typed gaps in the evaluator schema
Status: built
Verify: the evaluator schema returns gaps with kind and refers_to; a gap that refers to a check that passed is dropped and logged, shown by a test.

## Story S-eval-3: Retire the prose overrides
Status: ready
Verify: level_demand_misapplied, fundamentals_demand_misapplied, monthly_demand_misapplied and refusal_quotes_absent are removed, and the corpus check shows no verdict lost against the expectations file.
