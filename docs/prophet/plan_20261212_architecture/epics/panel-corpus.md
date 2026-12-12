# Epic: Measured checks over a kept panel corpus

Covers: CAP-01, CAP-02

## Story S-corpus-1: Archive each panel mission before its round is cleaned
Status: draft
Verify: let one panel round finish; see data/panel_corpus/<round>/ hold four .json.gz files whose answer, outcome and code sha match the round's record, while data/research_panel no longer holds the round.

## Story S-corpus-2: Seed the corpus from the missions still stored
Status: draft
Verify: run the seeding script; see one corpus file per mission.json under data/research_panel and data/panel_audits, and a count printed that equals the number found.

## Story S-corpus-3: Re-run the check set over the corpus with an expectations file
Status: draft
Verify: run the corpus check; it prints per check the missions that pass and fail, exits 0 against the reviewed expectations file, and exits 1 after one check is deliberately loosened in a scratch branch.

## Story S-corpus-4: Run the corpus check in the offline gate
Status: draft
Verify: scripts/check.sh runs the corpus check after pytest and fails when a verdict changes without an expectations update.
