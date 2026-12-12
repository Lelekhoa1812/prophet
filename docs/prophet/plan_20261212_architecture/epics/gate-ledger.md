# Epic: Recorded gate verdicts

Covers: CAP-07

## Story S-gate-1: Gate verdicts as ledger steps
Status: draft
Verify: run a scripted mission; the ledger holds a gate step per finish with the check-set version and each outcome.

## Story S-gate-2: Pin recorded verdicts on continue
Status: draft
Verify: continue a stored checkpointed mission after changing one check; it replays to the end of the stored steps without "replay diverged" and uses the recorded verdict.
