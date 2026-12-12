# Design

## Corpus layout
- Serves CAP-01, CAP-02, CAP-03
- `data/panel_corpus/<round>/<mission>.json.gz`: goal, answer as checked, answer as delivered, outcome, gate verdicts, the
  tool results the checks read (lead history without sub-agent transcripts), code sha, check-set version. Written by the panel
  loop before it cleans a round. `data/` stays git-ignored.
- `tests/prophet_agent/corpus_expectations.json`: per mission, the check names expected to fail. Reviewed by a person.

## Check outcome shape
- Serves CAP-02, CAP-04, CAP-05, CAP-07
- `{name, outcome: pass | fail | check_error, severity, detail, check_set}`. The check set has a version string that changes
  when any check's code changes (hash of the check modules).

## Answer object
- Serves CAP-06, CAP-08
- `Answer{claims: [Claim], scenarios: ScenarioSetRef, sections: [Section]}`; `Claim{id, kind: figure | range | total |
  probability | date, value, unit, period, entity, provenance: forecast | observed | source_claim | synthetic, source:
  market | model | judgement | tool, evidence: step or source id}`. Prose sections hold slot references `{claim:id}`.
  The schema lives in a contracts module that imports nothing from runtime or tools.
