# pass^k result: 10 rounds per key under one check set (2026-12-19)

## What was measured

- Four panel missions (EPL, GOLD, SPX, AURATE), 10 rounds each, 40 mission runs in total.
- The rounds come from three runs, all rescored under one check set, `95dae32f0e3b` (the check set after commit 18f066e):
  - `20261218-004445`: 5 rounds (rescored from its stored answers; its earlier results were under check set `0c636797235c`, and the clean counts did not change).
  - `20261219-112801`: 2 rounds. The run stopped in round 3 without an error. Cause not identified.
  - `20261219-140900`: 3 rounds, run to completion.
- Blocking checks only. The variance gate measures whether the corpus checks held, not whether the agent's answers were correct.
- Re-verified on 2026-12-19 under the current check set `029944f2a819` (the set after commit 5e317f0d). All three runs were rescored offline, with no model call, in scratch copies; the stored result files were not changed. The clean counts, pass^k values and the 1-of-10 whole-round count are identical to the table below.

- Re-verified again on 2026-12-20 under check set `2ced3c260d1b` (the set after the five new domains were added to the driver gates in `prediction_quality.py` and `goal.py`). The same three runs were rescored offline in scratch copies with no model call: 6, 6, 6 and 5 clean rounds of 10 (EPL, GOLD, SPX, AURATE), unchanged. The panel's four keys do not touch the new domains, so no change was expected.

- Re-verified a third time on 2026-12-20 under check set `16d65123d13b` (the set after the single-stock domain joined the driver gates). The same three runs, rescored offline in scratch copies with no model call: 6, 6, 6 and 5 clean rounds of 10, unchanged.

- Re-verified a fourth time on 2026-12-20 under check set `cd6e5df7a61f` (the set after the size hints for the election, tournament, awards, nature, business and public-finance domains were added in `driver_quality.py`). The same three runs, rescored offline in scratch copies with no model call: 6, 6, 6 and 5 clean rounds of 10, unchanged. The panel's four keys do not use those hints.

- Rescored on 2026-12-23 under check set `9d6bac01b5c3`, after the owner's decision of 2026-12-22 that only facts block. The same 40 stored
  answers give 9, 8, 9 and 8 clean rounds of 10 (EPL, GOLD, SPX, AURATE), 34 of 40, with all four keys clean in 5 of 10 rounds. The old
  checks, rerun the same day on the same files, still give 6, 6, 6 and 5. **No mission was run again, so this measures fewer refusals and
  not better answers.** What still blocks is a figure that contradicts a tool: `answer_ranges_match_pack`, `combination_claims`,
  `risk_readings_match`, `answer_data_end` and `answer_team_probability`. A first rescore in a second worktree was discarded: that folder lacked the stored
  sandbox files, which made two correct AURATE answers look refused.

- Rescored again on 2026-12-23 at `088143ee` (check set `3ccf171b826b`, after a delegated forecast is checked as the lead's own). The
  same 40 stored answers: 9, 8, 9 and 8 clean rounds, 34 of 40, all four keys in 5 of 10. No change, and the same limit applies.
- Rescored a third time on 2026-12-23 (check set `e16df2cd217e`, after the platform audit: a club's share became advice, made-up data
  still blocks). Same 40 stored answers: 10, 8, 9 and 8 clean rounds, 35 of 40, all four keys in 6 of 10. The one gain is a
  check that stopped blocking, not a better answer, and the same limit applies.

- Rescored a fourth time on 2026-12-24 (check set `0b75486ae110`, after the second audit round: a market price paired by wording became
  advice, a labelled judgement passes, recorded reply codes are not figures). Same 40 stored answers: 10, 8, 9 and 8 clean rounds, 35 of
  40, unchanged. No mission was run again.

## Result (checks of 2026-12-19)

| Key | Clean rounds | pass^1 | pass^5 | pass^10 |
| --- | --- | --- | --- | --- |
| EPL | 6 of 10 | 0.60 | 0.024 | 0 |
| GOLD | 6 of 10 | 0.60 | 0.024 | 0 |
| SPX | 6 of 10 | 0.60 | 0.024 | 0 |
| AURATE | 5 of 10 | 0.50 | 0.004 | 0 |

- 23 of 40 mission runs were clean.
- Whole rounds (all four keys clean in one round) were 1 of 10.
- pass^10 is 0 for every key: no key held every blocking check across all 10 rounds.

## Why the blocking checks failed

- `fundamentals_covered` fails mostly because the agent did not run the required calls: "scenarios applied: 0 of 2" and "families tested against the target: 0 of 2". The check is doing its job here.
- `league_backtest_stated` fails because the answer does not quote the season model's error. The check is doing its job.
- `driver_transmission` is the open question. Formatting is ruled out: removing thousands separators changed no results.

Citation test for the 261 untraced driver sizes:

| Cited source | Count | Outcome |
| --- | --- | --- |
| A sandbox step | 38 | In 20 the number is absent from the cited step. In 18 there is no number of two or more digits to test. Present in none. |
| A file, kept in the snapshot or not | 223 | 113 are not in the snapshot. 110 have no testable number. |

Where a number could be tested against its cited source, it was absent in all 20 cases, so the check is not reading too narrowly. The 223 file citations could not be settled: the cited files are not all kept in the snapshot, and 110 have no number to test. That is an unverified part of the result, not a finding that the check is correct.

## Limits

- Ten rounds per key is a small sample. pass^10 = 0 is an honest reading of these rounds, not a precise rate.
- The result was measured under `95dae32f0e3b` and re-verified under `029944f2a819`. Each later check-set change (for example the warnings added in 94b52184, ff163f84 and 5e317f0d) should be re-verified the same way before these figures are quoted for a newer tree.
- The journals are in `.goal-loop/passk.jsonl` and `.goal-loop/passk-failures.jsonl`, which are not committed.

2026-12-24, check set `31b8011c56b8` (a stalled lead's last turn, checker v3): re-scored from copies, unchanged at 10, 8, 9 and 8 clean of 10 (EPL, GOLD, SPX, AURATE).
2026-12-24, check set `b5644267b2d4` (impact map reminder): re-scored from copies, unchanged at 10, 8, 9 and 8 clean of 10.
