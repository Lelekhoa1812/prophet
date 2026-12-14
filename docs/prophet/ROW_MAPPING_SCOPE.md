# Mapping a computed value to its row: scope (roadmap item 8, row level)

Status: scoped 2026-12-14. Not built. The approach needs the owner's choice (below).
AXION SharePoint was not consulted.

## The gap

A landed CSV now has a span for each printed row (`<sha12>:row[i]`, `i` counted from 0 under the header). A value the sandbox
computes from the file (a mean, a forecast point, a change) has no row, so a citation of it can only name the file
(`<sha12>:data:0-<rows>`), which says nothing about which row the value came from.

## Two approaches

**A. The sandbox reports the rows it reads.** The sandbox loads a landed file through a helper that keeps each row's index, and
values carried through pandas operations keep that index. Strength: exact for values read directly. Weakness: aggregates (a mean, a
regression fit) come from many rows, so one row cannot be named; the approach then reports a range, and it has to track indices
through every operation the analyst writes. Cost: a sandbox change with its own tests and a replay check on stored runs.

**C. Lookup from the cited value (recommended for a first step).** The answer or scenario cites a value with its date (the
forecast's last observed point, a rate on a date). The check finds the row in the landed file with that date and value, and
returns its span. No sandbox change. Strength: works for any value that is a row of the file, including values the answer cites
from a printed row. Weakness: it cannot name the rows an aggregate came from; a value that is not a row (a fit, a mean) gets no
row span and the answer must say it is derived. Ambiguity (the same date and value twice) is refused, not guessed.

## Recommendation

Build C first. It keeps the check honest without changing how the analyst's code runs, and it covers the cited values that the
panel rounds mostly cite (rates, prices and dated points). Derived figures stay file-level, and the answer must label them as
derived, so a reader is not sent to a row that did not produce the figure.

## Decision needed

1. Approach: C first (recommended), A first, or both in sequence.
2. For derived figures (a mean or a fit), accept a file-level span labelled "derived" (recommended), or refuse to cite them with a span.

## Phases

- **R1:** the lookup function (date and value to row index) over a landed file, refusing ambiguity, with tests on stored CSVs.
- **R2:** the citation check accepts a row span when the cited value is in the row it names, not only when the row was printed.
- **R3 (only if approach A is chosen):** the sandbox row helper and its replay check.

## Status after 2026-12-14

- **R1 built:** `prophet_agent/research/row_lookup.py`, `locate_row(table, match, sha256)`. It matches cited column values (numbers by
  value, text trimmed) and returns `found` with `<sha12>:row[i]`, `not_found`, `ambiguous` (refused, no row), or `refused`. Tests:
  `tests/prophet_agent/research/test_row_lookup.py` (8 pass). Gate: 4940 passed, corpus PASS.
- **R2 not built, and blocked on a design call:** the citation check receives history, not the landed file's bytes, so it cannot look
  up a cited value's row yet. The choice is whether the check reads the file through the dataset store (the run's sandbox path) or the
  call that landed it stores the row index when it prints. The second is simpler and matches the current printed-row design.
- **R2 built (2026-12-14), on printed rows, not the store.** I chose the printed rows over reading the store: the landing result
  already prints its rows with their spans (`row_spans` with `first_rows`, `last_row_span` with `last_row`), so the check has the
  row's content without the file, and no plumbing to the store is needed. `check_row_values` in
  `prediction_quality.py` checks each cited row span in a scenario's evidence: the figures the evidence states must include one
  the printed row holds (thousands separators read). A row the tools did not print is left to `citation_span_exists`. Advisory (warn).
  Tests: 5 in `test_citation_span_check.py`. Gate: 4945 passed, corpus PASS.
- **Unprinted rows built (2026-12-14).** `check_row_values` reads a cited row the landing calls did not print from the landed
  file: the landing result names its dataset, the store gives the bytes, and the bytes must hash to the span's `<sha12>` before
  they are used. The service sets the store's folder (`prediction_quality.LANDED_ROOT`) for the length of a mission run and resets
  it after, so the offline corpus check does not read files and leaves such a row to `citation_span_exists`. Tests:
  `tests/prophet_agent/test_citation_span_check.py` (4 new: a real file checked, no store, a changed file refused, a row past the end)
  and `tests/prophet_agent/api/test_api.py` (the run sets and resets the folder). The R1 lookup (`locate_row`) is still not used by
  R2; the check reads the row by its index, which the landing already defines.