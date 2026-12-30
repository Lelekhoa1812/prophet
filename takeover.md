# Takeover: next steps for Prophet, from 31 December 2026

_Read `handoff.md` for rules and state. This file is the ordered work list._

## A. Open, needs an owner decision

1. **Claims in research answers that no check catches.** Seven are listed under "Research answer faults" in
   `docs/prophet/DELIVERY_DOD_20261230.md` (for example significance claimed after every test raised an error, and an
   annual total reported per quarter).
2. **Reverse-engineering top products and a best-practice research pass.** Not done in this goal.
3. **Kept corpus missions not reviewed** (1,143 at the last check). Neither reviewed nor accepted.

## B. Not verified

4. A planner marking an observed value `magnitude_kind: level` on a live mission: not seen in the research runs.
5. A live answer reporting an unfinished month as unfinished: not seen.
6. Why the panel round stalled on 30 December while test notebooks were being deleted: timing matches, mechanism not
   proven.

## C. Left as they are by choice

- Old answers keep what they printed. Commits `84801d22` and `a8d0acb2` keep their trailers (owner).

**Definition of done:** section A decided and done or accepted, and section B checked or accepted by the owner.
