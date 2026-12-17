# Seeded waiver review, 2026-12-16 (partial)

Status: **in progress**. This records what was verified and what is still open. It does not change any owner waiver.

## Scope

- `tests/prophet_agent/corpus_waivers.json`: 126 missions, 453 waivers, all `by: seed` (seeded 2026-12-15). There are no owner-made waivers.
- Each seeded (mission, check) pair was replayed with `corpus_check.verdict` against the stored evidence, and compared with the live run's recorded contract failures.

## 1. Artefacts cleared (not waivers): 142 seeds

| Check | Seeds | Evidence | Action |
| --- | --- | --- | --- |
| `deliverable_exists` | 71 | All 71 sit on missions with `sandbox_missing`. The live run never failed it (0 of 445 missions). | Fixed in `1e581a1`: unverifiable when the snapshot is missing. |
| `analysis_ledger` | 71 | All 71 sit on missions with `sandbox_missing`. The replay read "0 stages". The live run never failed it (0 of 445). | Fixed in `556cdd0`: same class and test. 71 verdicts re-baselined. |

The stored waivers for these 142 entries are now stale. Removing them is an owner act.

## 2. Still firing after the artefact fixes: 311 seeds

- **29** also failed in the live run. The live gate already saw these.
- **282** fail only on replay. The replay applies the checks as they stand now; the live run applied the checks as they were when the answer was written. So these are gaps the current rules enforce, not a change of verdict on the same text.

### Replay-only classification (282)

"Read" means every detail was read against the stored answer. "Sampled" means a random sample was checked against the stored answer text.

| Class | Seeds | Checks | How verified |
| --- | --- | --- | --- |
| Genuine: research gap | 96 | `driver_transmission` | Sampled, 6 missions. Each family has a direction ("higher yields push gold down") but no sized, timed push traced to a cited page. |
| Genuine: coverage gap | 67 | `fundamentals_covered` | Sampled, 4 missions. The driver map lacks a dimension (industrial, social, regulation), as the detail says. |
| Genuine: labelled wrongly | 17 | `market_probability_traced` | Sampled, 5 missions. Scenarios labelled `judgement` where a matching contract exists (for example judgement 0.034 against a YES price of 0.33). |
| Genuine: answer omits required text | 12 + 8 + 7 + 3 + 3 + 3 + 3 + 2 | `market_stated` (12), `members_stated` (8), `league_backtest_stated` (7), `risk_stated` (3), `calibration_stated` (3), `combination_stated` (2), `answer_band_coverage_matches_report` (3), `answer_measures_match` (3) | Sampled: 4 of the 12 `market_stated` and 2 of the 7 `league_backtest_stated`. The detail names the omitted figure. |
| Genuine: figure not in stored result | 3 + 2 + 1 + 1 + 1 + 1 | `answer_scores_match` (3), `answer_market_range_matches_benchmark` (2), `answer_team_probability` (1), `answer_sports_settings_match` (1), `answer_scan_consistent` (1), `answer_latest_value` (1) | Read: each gives a figure the stored result does not contain or contradicts. |
| Genuine: cause or source missing | 6 | `answer_causes_cited` | Sampled, 4 missions. Causes stated with no source id or test. |
| Genuine: stored reading contradicts answer | 4 + 2 | `risk_readings_match` (4), `answer_market_price` (2) | Read: each detail. |
| **Subtotal genuine** | **242** | | |
| Genuine: answer contradicts the calendar | 2 | `release_figures_match_calendar` (`20261214-110653/AURATE`, `20261206-040201/AURATE`) | Verified in this pass. The stored calendar reads the ABS October 2026 Labour Force release as 4.9% SA (official source, read 2026-11-30). In `20261214-110653` the driver table gives 4.1% as "ABS Labour Force Oct 2026, S36", but S36 is the RBA minutes page. The 4.1% matches only a third-party page (interlace.com.au) that quotes November 2026, which the calendar lists as not released until 2026-12-17. In `20261206-040201` the answer cites `event_calendar` step 7 for 4.1% Oct, and step 7 is the calendar that reads 4.9%. |
| Genuine: cited step is not a call of the mission | 1 | `scenarios_traced` (`20261206-001704/SPX`) | Verified in this pass. The live gate's stored reason says the Taiwan scenario cites `prediction_markets` step 55 while the mission holds prediction_markets only at steps 6 to 10. The stored evidence has 49 items, and step 55 lies beyond them. The live gate was right. The stored answer is `partial`. |
| Genuine: judgement not labelled | 1 | `scenarios_traced` (`20261206-083521/AURATE`) | Verified in this pass. Three scenario probabilities are `judgement`, and the answer does not use the word. The labelling rule dates from `e3280cf` (2026-11-30), before this run (2026-12-06). Open question: the stored status is `met`, so the live gate did not block it. Its path through the live gate is not explained here, and that is a possible live-gate gap. |
| Unresolved: left documented | 1 | `scenarios_traced` (`20261205-215613/SPX`) | The scenario cites "a5 step 56, risk_regime_step11". The replay cannot resolve a sub-agent's internal step numbers against the 39 stored evidence items, and the stored reason names only the market check. Not classified as a replay artefact or a genuine gap. |
| Open | 36 | `driver_claims_match_scan` | See section 3. |

Total: 242 + 4 + 36 = **282**. The four rows that replaced "Unverified" hold 5 seeds, not 4: `20261205-215613/SPX` (`scenarios_traced`) was missing from the earlier table. The stored record does not show whether it was among the 29 live failures or outside the 282. It is listed as unresolved above, and the total is not changed here.

## 3. `driver_claims_match_scan` (36 replay-only): split

The check fires on a sentence that says a driver was adopted or won while the stored driver scan adopted none. Its 74 flagged lines across the 36 seeds split as follows. The split is by the trigger sentence's text, read from the stored answer.

| Group | Lines | Reading | Class |
| --- | --- | --- | --- |
| Combination or centre (no driver named) | 22 | "The combination centre (...) was adopted." The adoption is of the forecast combination, not a driver. Two read in full, the rest by pattern. | Checker false positive, fixed in the commit that adds `tests/prophet_agent/test_driver_combination_claims.py`. The check now skips a combination or centre sentence that names no driver. 17 corpus missions re-baselined (only `driver_claims_match_scan` removed). Gate passes. |
| Named driver the scan did not adopt | 18 | A table row or sentence names a driver ("Real rates ... Adopted in real-yield model") that the scan rejected. The answer and the scan disagree. | Genuine conflict between answer and stored scan. |
| Forecaster, model or benchmark (no driver named) | 29 | "Adopted in real-yield model", "adopted as benchmarks". The adoption may refer to a forecaster rather than a driver. Whether it counts depends on whether the driver feeds that model. | Ambiguous. Needs an owner rule, not a matcher guess. |
| Driver-like, unlinked, scan adopted none | 5 | "All researched drivers were adopted as qualitative signals" against a scan that adopted none. Two read, three by pattern. | Genuine conflict (likely). |

## 4. Confidence and limits

- Genuine calls for the large groups rest on samples. The 282 replay-only seeds were not each read against their stored answer.
- The live run did not fail the 242 genuine seeds, so their rules are new relative to when those answers were written.
- No checker change was made in this iteration.

## 5. Decisions for the owner

1. Whether to remove the 142 stale `deliverable_exists` and `analysis_ledger` seeds from `corpus_waivers.json`. **Decided 2026-12-17: removed (710 lines of deletions only; corpus check re-run, see commit).**
2. Whether to keep the 242 genuine seeds as waivers while the research gaps (driver sizing, fundamentals coverage, judgement labels) are worked. Do not remove them. **Decided 2026-12-17: kept.**
3. Whether to change the live `driver_claims_match_scan` for the 22 combination lines. This changes live verdicts.
4. What counts as a driver claim when the adoption is of a forecaster (the 29 lines). The matcher cannot decide that alone.
5. Whether `20261206-083521/AURATE` passed the live gate as `met` with three unlabelled judgement scenarios. The labelling rule was in force before that run. Either the live path skips this check for that answer, or the stored text differs from what the gate saw. Not investigated in this pass.
