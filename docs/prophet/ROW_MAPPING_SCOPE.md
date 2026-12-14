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
