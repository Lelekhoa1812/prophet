# Research pass, 31 December 2026: comparable products, claim checking, forecasting practice

Three Haiku agents read public documentation and papers. The "In Prophet" column was checked again by searching the code.
"Not found" means a search did not find it, not that it cannot exist. The table describes Prophet before the owner's
choice of 31 December: build gaps 1 to 4 (see `DELIVERY_DOD_20261230.md`). Gaps 5 to 7 are not built.

## Gaps worth considering, most useful first

| # | Practice | In Prophet | Source |
|---|---|---|---|
| 1 | Check the period of a figure: an annual total reported as per quarter is a unit error | not found. This is one of the faults seen on 30 December | arXiv:2605.06635 (motivation only) |
| 2 | Give the reader a table of every backtest window: date, actual, forecast and range | partial: `forecast/rolling.py` keeps scores per window, not the values | [Nixtla cross-validation](https://www.nixtla.io/docs/forecasting/evaluation/cross_validation) |
| 3 | Score delivered scenario probabilities once outcomes are known | partial: match probabilities are Brier-scored (`runtime/outcome_record.py`); `runtime/overlay_record.py` logs scenario-weighted forecasts and whether the adjusted centre did better; no score of the scenario probabilities themselves | [ForecastBench](https://arxiv.org/html/2409.19839v5) |
| 4 | Cite only web addresses the run actually read | not found for the final answer; researcher claims are checked (`runtime/claims.py`) | [NVIDIA AI-Q documentation](https://docs.nvidia.com) (agent reading; page address not recorded) |
| 5 | Sample several independent judgements of a probability and pool them | not found; pooling covers statistical forecasts only (`forecast/ensemble.py`) | [Halawi et al.](https://arxiv.org/html/2402.18563v1) |
| 6 | Verify claims in a pass that does not see the draft | not found: the claim checker reads the answer itself | arXiv:2309.11495 |
| 7 | Let the reader choose the range level | partial: fixed at 10 to 90 per cent | [BigQuery AI.FORECAST](https://docs.cloud.google.com/bigquery/docs/reference/standard-sql/bigqueryml-syntax-ai-forecast) |

Costs: 5 and 6 add model calls to every run. 1, 2 and 4 are code only.

## Already in Prophet

Interval calibration on windows the band never saw (`forecast/calibrate.py`), past and known-future drivers
(`forecast/lab.py`), coverage monitoring on matured forecasts (`forecast/drift.py`), a log of every delivered forecast
(`runtime/track_record.py`), and tool errors stated to the writer and final check (31 December).

## Limits

- Vendor documentation says little about claim checking; the papers are the stronger source.
- Several pages were seen only as search snippets and are not relied on here. One source (Metaculus) refused access.
- Good Judgment findings were read from a secondary summary.
- The agents read parts of the papers, not their full methods.
