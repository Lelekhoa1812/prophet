# Epic: Check the text the person receives

Covers: CAP-03, CAP-04

## Story S-delivered-1: Run the answer checks after the code-written blocks are appended
Status: draft
Verify: replay the stored SPX answer of round 20261212-164932 from the corpus; the market-range mismatch in the code-written market block is reported before delivery, and a new test pins it.

## Story S-delivered-2: Make the market block and the market-range check read one source
Status: draft
Verify: the same stored answer passes both, and a test feeds one stored market record to both and compares their figures.

## Story S-delivered-3: Record check_error instead of failing open
Status: draft
Verify: make one check raise in a test; the gate records check_error with the exception class and the answer is not marked met.
