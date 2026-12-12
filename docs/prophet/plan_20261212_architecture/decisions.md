# Decisions

- 2026-12-12: The durable loop, the ledger, the NIM transport and the forecasting maths stay; the change is to the answer contract and how it is judged.
- 2026-12-12: No new regular expression over answer prose ships unless the corpus shows its verdicts.
- 2026-12-12: The 15 % bar and the judgement caps are unchanged by this plan.
- 2026-12-12: The owner chose the corpus epic first: keep every panel mission and re-run the checks over the corpus in the offline gate.
- 2026-12-12: The corpus lives in data/panel_corpus (git-ignored), compressed per mission, every round, no expiry while the disk allows; a reviewed subset may be promoted to test fixtures.
- 2026-12-12: A code-written block that disagrees with the sources the checks read is a code defect, so it is caught by the corpus check in the gate, across every kept answer, not at mission time where the model cannot fix it. The model's text keeps every check at mission time.
- 2026-12-12: The driver view block is not given the figure check: it quotes stored driver_map entries verbatim, each checked against its cited evidence when the call was made.
- 2026-12-12: The evaluator change ships as a new evaluator prompt version, replayed over the kept missions (live model calls) and compared with the current version before the panel uses it.
