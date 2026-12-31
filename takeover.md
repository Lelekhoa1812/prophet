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

5. A third live run found that no forecast tool ran and the answer did not say so, and that the lead repeated refused
   requests for sub-agents. Both fixes the owner chose are built (see "Third live run" in the delivery log).

## B. Not verified

Items keep their earlier numbers.

4. A planner marking an observed value `magnitude_kind: level` on a live mission: still not seen. The display was
   checked with a scripted mission (31 December).
6. Why the panel round stalled on 30 December: cannot be proven, because the panel loop has since deleted that round's
   notebooks. A slow ledger write is now logged with where it is in the code, so a repeat should name its holder.
7. The driver-row mark was checked in the console with a scripted mission, not yet on a live one.
8. A wrong figure that also appears elsewhere in the run passes the figure check (second live run: "household debt about
   180%" matched a backtest window number). Three stricter versions were measured and none was reliable; the owner chose to
   keep the current check (31 December, see the delivery log). Closing this needs tools that label each number they return.
11. The third live run tried sentence trimming: reports were kept, with a few process sentences cut over small numbers.
    The range statement, the accuracy paragraph and the month-end note could not fire, since no forecast tool ran.
12. Not tried live: the one-step pause, and the 31 December gap fixes (unfinished month
    from daily rows, the two facts below, the two-way driver-row mark, the slow-write log).
13. A published release listed as upcoming: the answer writer is now told a past date is never listed as coming up
    (composer.v16). Whether the writer follows it is untested; an automatic check was wrong too often (5 of 14 flags real).
14. A lane starting beside the lanes it depends on: lanes and the planner are now told that those started together cannot
    read a report that has not been handed over. The order is not enforced.
15. The driver-row mark fires on about 29% of sized rows on saved runs, mostly "not in the cited source" (the figure is
    printed elsewhere in the run, sometimes only by coincidence).

16. The model can write figures nothing calculated, up to a whole backtest (short live run of 31 December). They are now
    named under the answer (2a43be51), not removed; some named figures are correct sums. The range note (0d20370e) was
    seen on the same run.
17. The checks on answers written at the time limit ran on that live run, with the limit cut to 10 minutes. If the time
    budget ends during the checks, the written answer is returned unchecked. The figures note itself has not run live.

18. There is no cap on sub-agents per mission (owner, 1 January). Panel missions have no time limit either, so one can run
    for hours and hold up the next round; watch the round times. Not run live, nor is the final judge without earlier
    verdicts.

Items 5 and 9 were seen on live runs, and item 10 is fixed for series built from finer rows: see the delivery log.

## C. Left as they are by choice

- Old answers keep what they printed. Commits `84801d22` and `a8d0acb2` keep their trailers (owner).

**Definition of done:** section B checked or accepted by the owner.
**Met on 31 December:** the owner accepted what remains in section B as known gaps and closed this work.
