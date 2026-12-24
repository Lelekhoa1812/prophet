name: forecast_procedure
title: Forecasting a series, end to end
summary: Frame, inspect, prepare, compare with simple rules, forecast, check the range, choose the centre line.
aliases: forecast-procedure

# Forecasting a series, end to end

**A league or season is not a series.** For who wins a league, who goes down or how many points a club gets, read `league_season`
instead: simulate_season works the chances out from match results, and bookmaker odds are then a check on it, not the answer.

The order below is a good default. Skip what this series does not need, go back when a step surprises you, and say what you skipped.

1. **Frame.** Which decision, which unit, which horizon in the series' own steps, and which error costs more. For trading days, one month is 21 steps and calendar days times 5/7. Count from today: when the data end earlier, cover the gap as well.
2. **Look.** inspect_data, then a first cell with `sc.scan(df, time_col, value_col)`. Print the blockers and major findings and save them with `sc.write_scan(res)`. Learn what each column measures, its unit, and the series' clock. Weekends and holidays are not gaps in a trading-day series.
3. **Prepare.** `pl.prepare_series(df, value, time)` returns the series and a report. A blank is missing, never zero. Interpolate a short gap, list a long one in ignore_ranges, cut an unobserved tail, pass closed days as `closed=`. Save with `pl.save_series` and pass the series to tools by reference (`source: {run_id, file}`).
4. **Decide what the findings mean.** For each major finding, record a decision in the ledger under its id: `led = ps.Ledger.open('in/carried/ledger.json')`, `led.add(stage, finding, decision, evidence)`, `led.save()`. A level shift needs a dated cause or a test; otherwise write "unexplained, kept as observed". An outlier is a question first, an error second.
5. **Compare.** backtest_series at the horizon you will deliver scores TimesFM and the simple rules on the same past windows. Pass `season` only when the history holds three full cycles. A MASE above 1 is worse than repeating the last value. A few per cent over a few windows is noise.
6. **Try improvements as hypotheses.** Treatments (ignore_ranges, context_points, znorm, symmetric_averaging, cleaning) go through control_lab, and drivers through `with_covariates`. Use what wins on held-out windows. Report what was tried and dropped.
7. **Forecast.** Give TimesFM the whole prepared history with the configuration that won. Read the health verdict. `flat_unexpected` is a fault to repair: full history by reference, no context_points, no carried-forward tail, a shorter horizon. `flat_expected` means no repeating pattern was found.
8. **Range.** If the backtest's 80% range held much more or less often than 80%, call calibrate_intervals and use what it recommends.
9. **Deliver.** One forecast_report with the winning configuration, for one series or for up to 50 named series from `pl.save_panel`. The answer quotes its numbers.

**Which centre line**
- If a simple rule beat TimesFM, build the report with `centre` set to that rule. If they cannot be told apart, say so.
- `blend` averages TimesFM with the best rule, and `combination` weights several candidates by their past error. The report checks both and says whether to keep them: follow its check and quote the comparison with its sign.
- Before settling on a level, look for direction: a cycle, a calendar effect, a pull back towards a long-run level (mean reversion), a leading series, a known event. forecast_report also tests trend rules by itself and explains the result in tilt_check. If nothing holds up on past windows, deliver the level and its range and say what was tried. That is a finding, not a failure.
- A series that moves in decisions, such as a policy rate, is a path of holds and dated steps, not a smooth line.
- For intermittent demand, report expected demand beside the median, because the median understates volume.

**Panels.** Forecast each entity on its own and read each one's verdict. panel_backtest tests one global model across related entities. Use `panel_total` for the total: never add up series or their ranges.

**Totals.** Per-day range edges do not add up to a range for a total. Quote `total_range_80`.

**Too little to go on.** Data that are too short, constant, not numeric or without time order get an explanation of what is wrong and what would make a forecast possible.
