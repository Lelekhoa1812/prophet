# Takeover: next steps for Prophet, from 31 December 2026

_Read `handoff.md` for rules and state. This file is the ordered work list._

## A. Decided on 31 December and built

1. Failed calculations are stated to the writer and final check (9b91b2a3).
2. A short research pass is in `docs/prophet/RESEARCH_PASS_20261231.md`; gaps 1 to 4 are built.
3. A sample of 50 unreviewed corpus missions was checked; results and fixes are under "Corpus review and research gaps"
   in `docs/prophet/DELIVERY_DOD_20261230.md`. The other unreviewed missions stay unreviewed.

4. A live check found faults in an answer stored as verified (see "Live check of the 31 December changes" in the delivery
   log); the five fixes the owner chose are built.

Not built: research gaps 5 to 7, and a claim checker that reads the whole answer (the owner chose the cheaper statement
of failed calculations).

## B. Not verified

Items keep their earlier numbers.

4. A planner marking an observed value `magnitude_kind: level` on a live mission: still not seen.
6. Why the panel round stalled on 30 December while test notebooks were being deleted: timing matches, mechanism not
   proven.
7. The driver-row mark as shown in the console: the live run had no unfound figure to mark.
8. A wrong figure that also appears elsewhere in the run still passes the figure check.
9. The five fixes made after the live check have not been tried on a live mission.

Item 5 (an unfinished month reported as unfinished) was seen to fail on the live run and is fixed in code.

## C. Left as they are by choice

- Old answers keep what they printed. Commits `84801d22` and `a8d0acb2` keep their trailers (owner).

**Definition of done:** section B checked or accepted by the owner.
