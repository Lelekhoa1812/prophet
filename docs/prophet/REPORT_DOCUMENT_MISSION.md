# Report document mission (report.docx and report.pdf)

Opened 2026-12-06. Owner's ask: review how Prophet writes `report.docx` and `report.pdf`, set the highest bar for an
enterprise report (deep content, clean structure, justified text, tables, charts, diagrams), embed what Anthropic's docx and
pdf skills do, and verify the result visually and on live missions with real model calls.

## Baseline (what was wrong)

Measured on the code at `4968d6f` and on the files of real missions in `data/sandbox/*/out/`:

| # | Defect | Evidence |
|---|---|---|
| B1 | The report is written inside `forecast_report`, before the agent answers, so it can hold only the pack title, a one-paragraph method note and one chart. | `artifacts/build.py` `_TEMPLATE`: `doc.add_heading(title)`, `doc.add_paragraph(note)`, `doc.add_picture(...)` |
| B2 | The PDF is drawn on a raw canvas: the chart is placed at a fixed y and runs off the top of the page; the note is cut at six lines. | rendered baseline of run `e93a94a0`: chart clipped at the top, one page |
| B3 | No cover, contents, section numbers, page numbers, running header or footer, captions, sources, table styling or alt text. | both files |
| B4 | Word's default theme (Calibri heading in Word blue, left-aligned body); no hyphenation; the title is the pack's "Forecast" or "Dated". | rendered DOCX |
| B5 | None of the mission's evidence reaches the report: the answer, scenarios, backtest, driver scan, market and official benchmarks, the sources read, the limitations. | the answer of mission `5657c1a7` (7,900 characters, two tables) against its one-page report |
| B6 | Nothing checks the rendered pages. | no render step in the build or tests |

## Research (notes in `research_notes/Enterprise forecast report design/`)

- **Agent products** (`agent_report_generation.md`): no vendor publishes a section template; OpenAI and Google document a
  sources section, Microsoft's Analyst draws charts from Python. Only Anthropic's docx skill documents a render-and-review
  loop (LibreOffice to PDF to images) and schema validation; no consumer product documents checking its own exports.
- **Benchmarks** (`forecast_publication_benchmarks.md`): central bank outlook chapters put key judgements before the
  numbers, state the conditioning assumption (market pricing) and a dated cut-off, keep the central case apart from risks
  and scenarios, and end with a forecast table; the IMF adds revision columns and risk scenarios; sell-side notes lead
  with a page-one summary and key risks.
- **Typography** (`typography_implementation.md`): 45 to 90 characters a line; leading 120 to 145% of the type size;
  justified text needs hyphenation; python-docx 1.2 needs raw OOXML for TOC, fields, repeated header rows, cantSplit and
  alt text; ReportLab's TOC needs `multiBuild` with heading keys that are stable across passes; ReportLab output is not
  PDF/UA conformant.
- **Anthropic skills** (`docx` and `pdf`, Apache-2.0; see NOTICE.md): style every heading level with its own font,
  spacing and keep-with-next; real list numbering, never a typed bullet; fixed table widths with dual (grid and cell)
  widths; `clear` shading, never `solid`; a paragraph border for rules, not a table; render the file and look at the pages.
  The `docs` skill is a connector to Claude's own document service and cannot be embedded in Prophet.

## Design

- **Where:** a ledger step at the end of the lead's goal program (`goal._report_document`), after the answer is final.
  It calls the `report_document` tool through `ctx.call`, so the files are idempotent on replay and the files panel lists
  them like any pack. Only for the lead, only when the mission built a forecast deliverable (`forecast_report`,
  `scenario_forecast`, `simulate_season`), and a failed build never costs the answer.
- **Content** (`artifacts/report_content.py`): a document model written by code from the ledger, no model call. Sections:
  cover and document control; contents; 1 executive summary (headline, key figures, key judgements, how far to trust the
  centre line); 2 the forecast (fan chart, forecast table); 3 scenarios and risks; 4 accuracy on the series' own past;
  5 analysis and findings (the verified answer, its Markdown as numbered tables, lists and sub-sections); 6 drivers,
  benchmarks and calendar; 7 data and sources (datasets, every address read); 8 method, assumptions and limitations;
  appendix: evidence log. A section with no stored result is left out, never filled in.
- **Engine** (`artifacts/document.py`): pure module, no Prophet imports, run unchanged inside the sandbox. One model, two
  renderers (python-docx, ReportLab platypus) and a chart step that redraws the fan and scenario charts from the pack's own
  input at the text width.

### Layout rules (each is checked in `tests/prophet_agent/test_report_document.py` or by the render review)

| Rule | DOCX | PDF |
|---|---|---|
| A4, 22/20 mm top/bottom, 28 mm sides (154 mm, about 85 characters a line) | section margins | frame |
| Body 11 pt serif on 15 pt, justified, hyphenated, 6 pt after, widow and orphan control | Cambria, `jc=both`, `autoHyphenation` | STIX, `TA_JUSTIFY`, pyphen `en_GB` |
| Headings sans, numbered 1 / 1.1, never skipping a level, kept with the next block; H1 with a rule | Heading 1-3 styles | `Heading` flowable, `CondPageBreak` |
| Contents with section numbers | TOC field, entries prefilled, `updateFields` | `TableOfContents`, `multiBuild`, dot leaders |
| Running header (short title, data cut-off) and footer (reference, page X of Y), none on the cover | first-page header off, PAGE/NUMPAGES | page template, two-pass canvas |
| Tables: caption above, navy header repeated on every page, rows never split, numbers right-aligned, banding, source below, columns sized so no word splits | `tblHeader`, `cantSplit`, fixed grid | `repeatRows`, measured widths |
| Figures: centred at text width, numbered caption and source below, alt text | `wp:docPr descr` | `KeepTogether` |
| Callouts for key judgements, trust and notes; key-figure tiles | shaded single-cell table, left edge | table with left rule |
| Metadata and navigation | core properties | title, author, subject; bookmarks for every heading |

## Definition of done

1. Every section above is built from the ledger of a real mission, with no figure the ledger does not hold.
2. Both files render with no clipped figure, no split word in a table, no orphan heading, no overprinted header, and the
   same sections and numbers in DOCX and PDF (checked by rendering both and looking at every page).
3. The files appear in the mission's files panel and survive a replay without a second build.
4. Live: at least one panel round of real missions (real NIM model calls and tools) produces the report for every
   forecast mission, reviewed page by page.
5. The offline gate passes; the commit holds only this mission's files.

## Status

| Item | Status | Evidence |
|---|---|---|
| B1, B5 content from the ledger | built | `report_content.build_model`; rendered on mission `5657c1a7` (18 pages) |
| B2, B3, B4 layout | built | `document.py`; render review of all 18 PDF pages and the 15 LibreOffice pages of the DOCX |
| B6 render check | built | `test_the_sandbox_builds_both_files_to_the_layout_rules` (XML and PDF text); visual review by hand |
| Charts redrawn for the page | built | `draw_charts`: fan chart and scenario chart with both bands, last-data marker, legend below |
| Live missions | open | needs a panel round on the new commit |
| Pack's own report.docx/pdf | open | still the one-chart note written before the answer; to be rebuilt on the engine |
| Unit on the y axis | open | packs often carry no unit; to infer from the goal or the series metadata |
| DOCX contents page numbers | limited | Word fills them on opening (`updateFields`); LibreOffice and previews show the entries without numbers |
| Tagged PDF / PDF/UA | not met | ReportLab cannot produce it; alt text is in the DOCX only |
