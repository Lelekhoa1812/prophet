# Epic: Check the text the person receives

Covers: CAP-03, CAP-04

## Story S-delivered-1: Check the code-written blocks of every kept answer in the gate
Status: built
Verify: run the corpus check; each kept answer's code-written blocks get the market-range and figure checks, the model's text gets every check with the pages the mission read, and a block that disagrees with the sources is reported as "code-written <block>: <check> now fails".

## Story S-delivered-2: Make the market block and the market-range check read one source
Status: built
Verify: the same stored answer passes both, and a test feeds one stored market record to both and compares their figures.

## Story S-delivered-3: Record check_error instead of failing open
Status: built
Verify: make one check raise in a test; the gate records check_error with the exception class and the answer is not marked met.
