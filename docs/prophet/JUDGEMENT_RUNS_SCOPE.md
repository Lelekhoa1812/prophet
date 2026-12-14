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

## Live run (2026-12-15): fresh judgement pass, owner-approved

Owner approved the spend (15 calls, five stored missions) and chose the unit: a fresh judgement pass over stored evidence (not an
exact replay of the planner's step, which the stored history cannot reproduce faithfully). Harness: `scripts/judgement_spread.py --live`.
Scratch output: `data/judgement_spread/g2_fresh_pass_20261215-080548.json` (git-ignored, not delivered). Tests: `tests/prophet_agent/test_judgement_spread.py`.

Method: three passes per mission, each with the stored evidence minus the scenario call (results cut to 1,500 characters, the whole to
40,000), the scenario names only, and no stored probability or reason. Temperature is the transport default (0.2).

Results (probability, pass range across three passes; stored value for comparison):

| Mission | Scenario | Stored | Passes | Range |
| --- | --- | --- | --- | --- |
| AURATE 20261205-150339 | RBA holds longer | 0.30 | 0.30, 0.25, 0.25 | 0.05 |
| AURATE 20261205-150339 | Global trade shock | 0.15 | 0.15 x 3 | 0.00 |
| AURATE 20261205-150339 | Productivity boom | 0.10 | 0.10 x 3 | 0.00 |
| GOLD 20261205-150339 | Middle East escalation | 0.15 | 0.15 x 3 | 0.00 |
| GOLD 20261205-150339 | Central bank buying slows | 0.20 | 0.10 x 3 | 0.00 |
| GOLD 20261205-150339 | US fiscal crisis | 0.10 | 0.08 x 3 | 0.00 |
| SPX 20261205-150339 | AI capex disappointment | 0.20 | 0.15, 0.20, 0.20 | 0.05 |
| SPX 20261205-150339 | Tariff truce breaks down | 0.15 | 0.10, 0.15, 0.15 | 0.05 |
| AURATE 20261205-154812 | RBA holds longer than market | 0.30 | 0.35 x 3 | 0.00 |
| AURATE 20261205-154812 | Inflation re-accelerates | 0.15 | 0.20 x 3 | 0.00 |
| GOLD 20261205-154812 | Geopolitical escalation | 0.075 | 0.35 x 3 | 0.00 |

Shifts (per cent) moved by at most 5 points across passes (GOLD 20261205-150339, US fiscal crisis: 5, 5, 10) and by 3 to 4 points in SPX.

What this says, and what it does not:
- Within-pass spread is small: at most 0.05 on probability and 5 points on shift. This is the spread of one prompt at low temperature, so it is a floor. The planner's real spread across different runs is not measured.
- Fresh judgement disagrees with the stored probability in several places, by more than the within-pass spread: GOLD 20261205-154812 "Geopolitical escalation" is stored at 0.075 and the fresh passes say 0.35; GOLD 20261205-150339 "Central bank buying slows" is stored at 0.20 and the fresh passes say 0.10. These differences are the larger signal, and they bear on option B or C.
- Five rate-limited attempts (HTTP 429) on key slots failed over and every pass still returned a reply. The call count may be above 15 because of these retries.
- Scenario names were matched exactly; no scenario went unmatched.

Next decision for the owner (not started): whether to measure the planner's own step (the replay the stored history cannot reproduce), or to move
to option B or C given the disagreement above. No delivered number has changed.

## Planner-step replay: feasibility checked (2026-12-15)

Not possible from stored data. A corpus mission keeps each planner decision (`steps`: the plan's chosen action and arguments) and the
tool evidence, but not the prompt the planner saw. That prompt is built from the goal, the live context at the time, the evidence
rendering, the memo and any notes sent mid-run, and none of those is stored as sent. Replaying the step would need the prompt
captured in a future run (a runtime change that writes prompts to the ledger). That is an owner decision, not built.

## Owner decisions (2026-12-15)

- Direction: **C, record the spread and deliver one pass.** No delivered number changes. Not started: option C needs the extra judgement
  calls on every mission, and the spend and frequency are not yet approved (decision 3 above). Until then, no extra calls are made.
- Planner prompts: **not stored now.** The planner-step replay stays unmeasured (see the feasibility note above).
