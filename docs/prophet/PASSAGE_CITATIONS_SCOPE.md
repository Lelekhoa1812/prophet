# Passage-level citations: scope (roadmap item 8)

Status: scoped 2026-12-14. Not built. Each phase needs the owner's approval of its decisions before code.
AXION SharePoint was not consulted.

## What exists today

- **Answers cite by step, not by passage.** Evidence strings name the tool call they rest on ("web_research step 20",
  "market_benchmark step 9"). `_cited_calls` in `runtime/prediction_quality.py` traces a figure to the call's result. A figure
  is checked against the whole result, not against the passage or row it came from.
- **Pages are stored as whole text.** `research/fetch.py` returns a `Page` with extracted text, a publication date and a status.
  No passage offsets or ids are kept, so a reader cannot be sent to the sentence that carries a figure.
- **Series and tables are returned as values with dates.** Tool results do not name row ranges, so a reader cannot be sent to
  the rows a figure came from.
- **The sources panel lists files and kept tables** (`web/src/components/SourcesPanel.tsx`), not passages. Quick answers number
  their sources as a list and check the numbers they cite (`api/quick_answer.py`, `cited_numbers`, `early_citations`).

## What the roadmap asks

A reviewer can check the exact passage or row behind a figure: a citation that deep-links to the passage used in a page, or the
rows or cells used in a table. Glean's deep-linked citations and the Anthropic Citations API are the references
(`reports/Enterprise chat assistant features.md`, item 8).

## Proposed phases

**Phase 1: spans from the tools (data only, no UI, no answer change).**
- `fetch.py`: keep the extracted text as paragraphs with a stable id (paragraph index plus a short hash). Store it with the page.
- Series and table tools: return the row range (first and last row index, dates) for each value they report.
- Replay: old stored results have no spans and stay valid; a span is only required for new results.
- Tests: spans round-trip through the stored result; old results still load.
- Gate: `scripts/check.sh`. No corpus verdict should change, because no check reads spans yet.

**Phase 2: answers cite a span (advisory first).**
- The planner names a span with its step: `[step 20 ¶7]` or `[step 9 rows 40-52]`. The evidence field takes the same form.
- A new check, `citation_span_exists`, confirms the span is in the cited result and that the figure is in that span. Warn level
  first, measured on the stored corpus, as the label and sign checks were. It blocks only after a measured run.
- Prompt change: the planner and evaluator prompts change, so this is a versioned prompt contract (`prompts/`). It needs a
  panel run to measure, not only tests.

**Phase 3: the reader sees the span.**
- Answer chips link to the passage in the sources panel (highlighted paragraph) or to the table rows (highlighted range).
- Quick answers: the numbered list links to the page and paragraph, not only the URL.
- Tests: the link resolves to the stored span; a missing span shows the source without a broken link.

## Decisions for the owner

1. **Granularity:** paragraph (proposed) or sentence. Sentences are more precise but are harder for the planner to cite correctly.
2. **Storing page text:** the full extracted text of a fetched page is kept in the mission's data. Confirm this is allowed for the
   sources in use (the licence rule is that licence wording lives only in docs; this is a storage question, not a wording one).
3. **Blocking:** advisory (warn) first, as proposed, then block after a measured run; or block from the start.
4. **Prompt change:** Phase 2 changes the planner and evaluator prompts. Accept a panel run to measure it before it is the default.

## Risks

- A wrong span passes as a citation if the check only confirms the span exists. The check must also confirm the figure is in it.
- Long pages make the stored result larger; the current cap on result size applies and must be checked.
- Planner citations may drift to the nearest paragraph; the warn-first measurement is the guard.

## Effort

Three batches, each with its own gate; Phase 2 also needs a panel round to measure. Phase 1 is independent of the others and
can be built once decision 2 is confirmed.
