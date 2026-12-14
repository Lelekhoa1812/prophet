# Search quality evaluation: scope (gap analysis P8 and P9)

Status: scoped 2026-12-14. Not built. Needs the owner's decisions below before any live search is run.
AXION SharePoint was not consulted.

## The question

P9: with the FreeRouter budget spent, a question the system answered correctly at midday ("the RBA December decision")
came back "not in the sources". P8 is the same family: driver sizes were cited to a page that did not print them, which
the system refused correctly.

Code reading (2026-12-14): `research/search.py` tries the free backends first in fallback mode (`bingweb`, `yahoo`,
`bingnews`, `bing`, `google`, `auto`, `brave`, `mojeek`) and asks FreeRouter last. So a spent FreeRouter budget falls
through to the free backends, and nothing is faulty in the fallback. The open question is whether the free backends
return the right pages for these questions, and whether the answer changes with the backend order.

The honest "not found" is right when the sources lack the answer. The evaluation must therefore first confirm that the gold
source exists and prints the answer, before it counts a miss against search.

## What the offline evals cannot do

`docs/prophet/EVALS.md` replays recorded results, so it cannot measure ranking: the recorded results are fixed. The
measurement needs live search, which means a separate live harness, not part of `scripts/check.sh`.

## Proposed design

**Instrument.** A labelled question set built from stored answers that were correct:
- each question, its date and the owner's note of what a good answer says;
- the gold source: URL, the exact passage text (checked to appear in the stored page), and the date it was published;
- at least one question per driver family in use (rates, inflation, league tables, commodity prices).

**Arms.** Each question run through: the current fallback order; FreeRouter first (`PROPHET_FR_SEARCH=first`); each free
backend alone. Same date and same snapshot for every arm, since search results drift over time.

**Metrics.**
- gold recall at 8: the gold URL appears in the top 8 hits;
- passage hit: the gold passage text appears in the best passages of a fetch of that URL;
- the backend that found it, and the budget spent;
- latency per arm.

**Report.** One table per arm, the misses listed by question, and a recommendation on backend order. No change to the
default order is made by the harness; the owner decides from the report.

## Decisions for the owner

1. **Question set size and source.** Suggested: 20 questions taken from stored correct answers (the RBA decision, the
   EPL driver sizes, and 18 more from the panel rounds). Or a smaller set of 10 first.
2. **Live cost.** Each run uses live search and fetches pages, and FreeRouter calls spend its shared daily quota. Confirm the
   FreeRouter arm may spend budget, and how many runs per week.
3. **Repeats.** Search results change between runs. Suggested: 3 runs per arm on the same day, reported as a spread.
4. **What counts as a pass.** Suggested: gold recall at 8 of at least 80% for the chosen arm, and no arm with a lower
   passage hit rate than the current order.

## Risks

- A labelled set taken from answers that were correct may favour the current backends. Mitigation: add questions where the
  system answered badly, once they are known.
- Live results depend on the day. Mitigation: the same snapshot date for every arm, and the spread across repeats.
- The eval itself can exhaust the FreeRouter quota that the panel needs. Mitigation: run it outside panel hours, or with a
  FreeRouter cap set in the harness.

## Phases

- **E1:** build the labelled set and check every gold passage appears in its stored page (offline, from the database).
- **E2:** the live harness, with the arms and the metrics above, run once to check it works.
- **E3:** the full run, 3 repeats per arm, and the report. No backend change without the owner's decision.

Each phase is its own batch with its own gate. E1 needs no live search and can start once decision 1 is answered.

## Status after 2026-12-14: E1 drafted, awaiting owner labels

- `docs/prophet/search_eval/gold_draft.json`: 20 draft items (5 each for gold, S&P 500, EPL, RBA). Every gold passage appears verbatim
  in its cached page (20 of 20). No `good_answer_note` is written: the owner writes it for each item.
- Known weak: the automatic filter checks the figure pattern and the source, not that the passage answers the question. Several
  items are off-topic (a standings report, a sports preview, a rate-rise article, an inflation table). They must be dropped or
  replaced by the owner before E2.
- Decision 1 (set size) is answered by the draft as 20; the owner confirms it.
- E2 and E3 still need decisions 2 to 4 (live cost, repeats, pass criterion).

## E1 draft status (2026-12-14, replacements)

- The gold draft (`docs/prophet/search_eval/gold_draft.json`) now has all 20 items usable, each with a provisional note.
  Six DROP items were replaced from completed panel missions (E1-01, 02, 04, 08, 09, 11), and the four gold DROP items
  (E1-05, 12, 15, 18) from dated spot-price passages in the offline research cache (goldratesdaily, Dorex, Livemint, Invezz).
- Each passage is checked to appear verbatim in its stored page. The gold passages come from the research cache, not from
  panel runs, so E1 has no gold items from a live search yet.
- Every label is still provisional until the owner confirms it. `tests/prophet_agent/test_search_eval_gold.py` pins the file's shape.

## Planner (2026-12-14)

- `scripts/search_eval.py --dry-run` plans the comparison: the 17 usable E1 items (three dropped 2026-12-15, see gold_draft.json label_rule), 10 arms (the current order, FreeRouter first,
  and each of the 8 free backends alone), 3 repeats, which is 510 search calls if run live. Two arms may spend FreeRouter quota.
  It makes no search call. A live run is refused until the owner settles decisions 2 to 4 above.
- Tests: `tests/prophet_agent/test_search_eval_plan.py` (7 pass with the gate: 4965 passed, corpus PASS).

## Owner decision (2026-12-15)

- E2 and E3 wait until the E1 labels exist. The owner writes the `good_answer_note` for each draft item and drops or replaces
  the off-topic ones. No live search or model spend until then.
