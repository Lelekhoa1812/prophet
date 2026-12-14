# G2: repeated judgement runs with a median: scope

Status: scoped 2026-12-14. Not built. Needs the owner's decisions below before any live model run. AXION SharePoint was not consulted.

## The gap

Scenario probabilities and shifts come from one planner pass (`docs/prophet/GAP_ANALYSIS_20261211.md`, G2). One pass gives one
judgement, and nothing shows how far a second pass would have moved it. The delivered probabilities therefore carry an unmeasured
spread.

## What the code does today

- A mission's scenario_forecast call takes its scenarios from the planner's reasoning in that run. There is one pass per run.
- Judgement probabilities are labelled `judgement` and checked by the advisory checks (`check_scenario_label_consistent`,
  `check_scenario_depth`, `check_scenario_sign_consistent`).
- The judgement weight in the forecast is capped (the 0.50/0.25/0.10 caps from mission 20, `docs/prophet/AGENT_PLATFORM_MISSION_18.md`).

## Options

- **A. Measure first, change nothing (recommended).** Take a stored mission's scenario inputs and run the judgement step three more
  times, off the delivered path, writing only to a scratch file. Report the spread of each probability and shift. No delivered
  number changes. This answers whether a median is needed before anyone pays for it.
- **B. Median of three, delivered.** Every mission runs the judgement three times and delivers the median. Changes every delivered
  number and triples the judgement calls. Only after A shows a spread that matters.
- **C. Record the spread, deliver one pass.** Keep one delivered pass and store the other runs beside it as evidence. Costs the
  same as B but changes no delivered number.

## Recommendation

A first. It costs three model calls per measured mission, runs off the delivered path, and decides between B and C with evidence.

## Decisions for the owner

1. Option A now, or do you want B or C directly?
2. For A, how many stored missions to measure (5 suggested) and which models may be called (the planner's active provider only, suggested).
3. Cost: each measured mission uses about three judgement calls. Confirm that this spend is acceptable and how often.
4. For B or C, is changing delivered probabilities acceptable (B changes them; C does not)?

## Links

- The cap pause (`docs/prophet/CAP_PAUSE_SCOPE.md`): repeated runs raise token spend, so the budget gate matters here too.
- The scenario warnings traced on 2026-12-14 (`docs/prophet/AGENT_PLATFORM_MISSION_18.md`): a spread in judgement shows up there first.

## Harness (2026-12-14): dry run only

- `scripts/judgement_spread.py --dry-run` lists the first stored missions whose newest scenario has judgement rows and counts the
  calls a live measurement would make (5 missions, 3 passes each = 15 calls). It makes no model call.
- A live run is refused without `--dry-run` until the owner approves the spend and the unit. The unit is still open: the planner's
  scenario decision repeated from the stored history, which the live pass has to reproduce.
- The pool is large: 222 stored missions have a scenario call, 218 with judgement rows.
