# Passage-level citations: scope (roadmap item 8)

Status: scoped 2026-12-14. Phase 1 built 2026-12-14 (page passages and table spans per table; row-level series spans not built). Phase 2 built as an advisory check and tool-description change (2026-12-14); not yet measured by a panel round. Phase 3 not built. Decisions 1 and 2 chosen by the owner
(paragraph; keep page text). Each later phase needs its own approval before code.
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

**Phase 1: spans from the tools (data only, no UI, no answer change). Built for page passages.**
- Built: each passage from `web_fetch` (with queries), `find_in_page` and `web_research` carries `span` =
  `<first 12 characters of the page sha256>:<start>-<end>`, the exact range of the stored page text (`with_spans` in
  `research/passages.py`). Passages are paragraph-aware windows, and tests check every span is an exact slice of the text.
- Built: each table listed by `web_fetch` and `find_in_page` carries `span` = `<page sha12>:<locator>:0-<row_count>`, naming the
  whole table (its locator is the one `download_web_data` takes). It is per table, not per row.
- Built: a landed CSV carries a span for its file, `<sha12>:data:0-<rows>`, from the bytes and the row count (`_result` in
  `tools/opendata_tools.py`). It names the whole file, as a table span names the whole table.
- Built: each row the landed-file result prints has its own span, `<sha12>:row[i]` (data row i, from 0 under the header), and the
  last row has `last_row_span`. The citation check accepts a row span a landing call printed; the resolver refuses row spans as
  file spans. The check confirms a row was printed, not that a value is in it.
- Not built: mapping a value the sandbox computes back to the row it came from. That needs the sandbox to report row indices.
- Page text: already stored in the research cache with its sha256; passages are paragraph windows over it (no new storage).
- Series and table tools: still to return the row range (first and last row index, dates) for each value they report.
- Replay: old stored results have no spans and stay valid; a span is only required for new results.
- Gate: `scripts/check.sh`. No corpus verdict should change, because no check reads spans yet.

**Phase 2: answers cite a span (advisory first).**
- Built: `check_citation_spans` in `runtime/prediction_quality.py` (warn level). A span token in the newest scenario_forecast's
  evidence must appear in a successful tool result of the mission; the call's own arguments do not count. Spans are opt-in: evidence
  with no span is not read. Tests: `tests/prophet_agent/test_citation_span_check.py` (6).
- Prompt change: the span sentence was added to the web_fetch, find_in_page and web_research tool descriptions, not a separate
  prompt file (none exists in this repo). Measured by panel rounds, not yet.
- Not built: a versioned prompt contract; the check covers scenario evidence only, not driver_map findings.
- The planner names a span with its step: `[step 20 ¶7]` or `[step 9 rows 40-52]`. The evidence field takes the same form.
- A new check, `citation_span_exists`, confirms the span is in the cited result and that the figure is in that span. Warn level
  first, measured on the stored corpus, as the label and sign checks were. It blocks only after a measured run.
- Prompt change: the planner and evaluator prompts change, so this is a versioned prompt contract (`prompts/`). It needs a
  panel run to measure, not only tests.

**Phase 3: the reader sees the span.**
- Groundwork built (2026-12-14): `resolve_span` in `research/fetch.py` returns the exact stored text a passage span names, with 200
  characters of context either side, or a table's locator and rows. It refuses a span with no page, two pages with the same hash
  prefix, a failed page, or a range outside the text. `GET /api/research/span?span=` exposes it, read-only and with no network.
  Tests: `tests/prophet_agent/test_span_resolver.py` (8). Known limit: each lookup reads every cached page file (no index).
- Built: answers render each span as a chip (web/src/lib/spanTokens.ts, Markdown.tsx SpanChip). A chip opens the stored passage with
  its context, or a table's locator and rows, or says why the span cannot be checked. The span is read on the first open. Spans
  are linked before rendering, skipping code and existing links. The sanitiser percent-encodes table spans; the href is decoded
  before it is matched. Tests: web/tests/span-tokens.test.ts (8). tsc and vite build pass.
- Not verified: a chip in a real answer. No measured answer carries a span yet (Phase 2 measurement), so the chip was checked by
  the sanitiser's syntax tree and by the tests, not in the browser.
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
