name: profile_data
title: First contact profile
summary: Profile a new dataset before modelling: schema, keys, time index, coverage and units.
aliases: first-contact-profile

# First contact: profile before you model

Use this for a dataset the run has not profiled yet, before cleaning, forecasting or charting it. Its job is to decide whether the data can be forecast at all.

1. Record provenance: what one row means, the unit, the currency, the timezone, and whether values are period totals or cumulative. If any of these is unknown for a value column, stop and ask.
2. Load with `pl.load`. Read `df.attrs["report"]` for converted columns, failed cells and ambiguous dates. Never ignore the report.
3. Check keys: the series identifier plus the timestamp must be unique. Identical duplicate rows: drop and log the count. Same key with conflicting values: stop that series.
4. Check the time index: parse, sort, find the regular step, count missing stamps, and detect a partial last period.
5. Measure coverage per series: first and last date with a valid value, count of active periods, and leading and trailing zeros. Fewer than about two seasonal cycles of active history means not forecastable at this grain (proposed default).
6. Find the period with `pl.dominant_period` and confirm it with `pl.find_season`. Treat a weak or multiple period as a question, not a fact.
7. Compare levels over time. A median jump of 10 times or more with no documented event is a unit change: stop and escalate (proposed default).

```python
import prophet_lib as pl
df = pl.load("in/sales.csv")
print(df.attrs["report"])                              # converted columns, failed cells
s, rep = pl.prepare_series(df, value="units", time="date", freq="D")
# if rows share a date, name the method: agg="mean", "last" or "sum" (only for parts of one total)
print(rep)                                             # every choice made, including trimmed tails
period, strength = pl.dominant_period(s.to_numpy())
print(period, strength)
```

Decision rules:
- If a column that should be numeric holds free text in more than a small share of rows, fix the parse before anything else.
- If a whole group of series stops on the same date, suspect a feed outage, not demand.
- If identifiers have lost leading zeros, reload them as text.
- If the profile contradicts the brief (wrong grain, wrong unit, wrong date range), report that before modelling.

Record the profile as a short table (rows, keys, date range, coverage, flags) and add it to the ledger. A clean-looking plot is a hypothesis, not a finding.

Record the profile in the ledger, so every later number traces to what was checked. Do not drop series silently. Do not treat a complete-looking table as complete. Do not ignore the loader's report. Do not assume a unit or a timezone that nobody stated.

## The scan

The scan reads the table and changes nothing, so it is a safe look at the blockers before you decide anything.

```python
import prophet_scan as sc; r = sc.scan(df, "date", "units", entity_cols=["sku"], freq="D")
for f in r["findings"]:
    if f["severity"] in ("blocker", "major"):
        print(f["id"], f["scope"], f["decision_needed"])
```

Do not forecast while a blocker is unresolved or a major finding has no ledger decision; record one for each in the Ledger.
