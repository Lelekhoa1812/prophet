# Takeover: next steps for Prophet, from 31 December 2026

_Read `handoff.md` for rules and state. This file is the ordered work list._

## A. Decided on 31 December and built

1. Failed calculations are stated to the writer and final check (9b91b2a3).
2. A short research pass is in `docs/prophet/RESEARCH_PASS_20261231.md`; gaps 1 to 4 are built.
3. A sample of 50 unreviewed corpus missions was checked; results and fixes are under "Corpus review and research gaps"
   in `docs/prophet/DELIVERY_DOD_20261230.md`. The other unreviewed missions stay unreviewed.

Not built: research gaps 5 to 7, and a claim checker that reads the whole answer (the owner chose the cheaper statement
of failed calculations).

## B. Not verified

4. A planner marking an observed value `magnitude_kind: level` on a live mission: not seen in the research runs.
5. A live answer reporting an unfinished month as unfinished: not seen.
6. Why the panel round stalled on 30 December while test notebooks were being deleted: timing matches, mechanism not
   proven.
7. On a live mission: the period and link notes, the driver-row mark and the backtest table in the console.
8. A wrong figure that also appears elsewhere in the run still passes the figure check.

## C. Left as they are by choice

- Old answers keep what they printed. Commits `84801d22` and `a8d0acb2` keep their trailers (owner).

**Definition of done:** section B checked or accepted by the owner.
