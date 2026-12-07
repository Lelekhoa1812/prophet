# Mission 19: validity and depth of the indirect and fundamental drivers in finished answers

Owner goal (standing, 2026-12-07): predictions must account for indirect and fundamental factors (political, geopolitical, economic,
industrial, social) with higher validity and depth. This mission audits what the finished answers of the four active panel targets
(AURATE, EPL, GOLD, SPX) say about their drivers, writes the standard they are held to, and enforces the part of it that can be
checked from the ledger. Figures below are stored values of live panel missions on sha `cd3203e` (real staging runs, not synthetic).
The AXION SharePoint guidance was not consulted (standing instruction).

## 1. Method

Sources: the stored answers (`missions.answer_json -> answer, evidence`) of the missions that were still in the working database on
2026-12-07 (older missions had been cleaned up): AURATE `7740a480`, `368e2665`; GOLD `17fcd04f`, `9fd7fbd6`; SPX `cf4f8621`
(partial, `answer_market_price`) and `e09d3af9` (partial); EPL `47000fa5` (done_verified) and `c598d2d2` (partial, no driver map).
No SPX answer from a done_verified round was left to read, so SPX is scored on two partial answers. Research notes read:
`reports/Geopolitical risk and structural drivers.md`, `research_notes/Durable subagents and forecast drivers/institutional_driver_methods.md`
(the Fed, BoE and IMF scenario practice, the nine-field driver checklist).

Rubric, per driver (the institutional checklist, made checkable): (1) dated reading from a source the mission fetched; (2) mechanism;
(3) sign; (4) magnitude (a shift or coefficient with its basis); (5) lag; (6) evidence strength (adopted by a held-out test, tested
with no effect, read only, narrated or not retrieved); (7) counter-evidence; (8) scenario probability with its source (market, model,
judgement) and an outside-view base rate before the inside-view adjustment; (9) what would change the view: a dated observable and a
threshold; (10) tested or only narrated. A claim in the answer is also checked against the stored tool result it quotes.

## 2. Measured weaknesses (before)

Driver records written to `driver_map` by the six AURATE, GOLD and SPX missions (90 findings):

| Field | Findings with it | Share |
|---|---|---|
| recorded as not retrieved, blocked or unavailable (a gap) but counted as researched | 24 | 27 % |
| dated figure in the signal | 57 | 63 % |
| source id that traces to a call | 57 | 63 % |
| sign (up or down) | 45 | 50 % |
| a number in the effect (magnitude) | 19 | 21 % |
| lag or timing words | 3 | 3 % |
| counter-evidence | 6 | 7 % |
| trigger (what would change the view) | 0 | 0 % |
| kind "tested" | 13 | 14 % |

Concrete failures in finished answers, each against a stored result:

- **Narrated test results contradict the stored scan (GOLD `9fd7fbd6`, done_verified).** The tested table said real rates
  "Won: MASE gain 0.12, monthly-change correlation -0.31", the dollar "Won: MASE gain 0.08" and inflation expectations "Won: MASE
  gain 0.05"; the code-written scan under the same answer scored DFII10 at -2.3 % (no evidence), DTWEXBGS at -6.6 % (harmful) and
  T10YIE at -0.5 % (no evidence), and "none improved the forecast". No -0.31 exists in any stored result. Six lines of the answer made
  this claim.
- **Risk-index readings misquoted (GOLD `9fd7fbd6`, `17fcd04f`).** `9fd7fbd6` wrote "GPR ... low regime, 11th percentile"; stored
  risk_regime: 59th percentile, regime mid. `17fcd04f` wrote "GPR index at 142 (78th percentile)"; stored: 119.04, 59th percentile.
- **An event study that was not run (GOLD `9fd7fbd6`).** "event study shows +$100-300/oz during escalation"; the stored study says
  `measured: false` (it does not load historical index vintages). The same claim sat in the scenario evidence (+12 % at 15 % judgement).
- **Figures contradicting an official release the mission itself read (AURATE `368e2665`, `7740a480`).** Both answers state
  "Unemployment 4.1 % Oct 2026" (sub-agent a4); the event calendar had read the ABS release at 4.9 % (the research note's RBA H5 read agrees).
  The driver record also carried "RBA cash rate target raised to 4.35 % at November 2026" where the calendar read 4.85 %.
- **Gaps counted as research.** AURATE `368e2665` recorded 23 findings; 9 said "not retrieved", "not downloaded", "blocked by consent
  wall" (fiscal policy, oil, trade, consumer confidence, bank-bill futures), and the gate still reported 14 families researched.
  After excluding them the same record holds 12 quantified findings in 8 families.
- **Measured political readings unused (AURATE).** risk_regime read Australia's policy uncertainty at the 90th percentile of ten years
  (3-month change +49.8); neither answer used it, and the political row was "fiscal policy ... not retrieved".
- **No outside view anywhere.** 17 of 18 judgement-probability scenarios across the six missions carry no base rate or reference class
  in their evidence (for example AURATE sticky inflation 30 %, China hard landing 15 %; GOLD geopolitical escalation 15 %, Fed cuts
  2.8 %). The recession model's own base rate (118 of 533 labelled months, 22.1 %) was stored and not shown.
- **Shifts without a basis.** Scenario shifts (-15 %, +12 %, -8 % for Taiwan at 3 %) are judgement; the research note puts a large
  geopolitical shock at about a 2 % peak equity fall, and no answer reconciles its shift with a stated range.
- **Counter-evidence noted and not used.** GOLD `17fcd04f` scenario "Fed cuts accelerate 25 %" (judgement, +7 %) stands beside its own
  outside-context line that the market prices hikes (about 75 % to 4.50-4.75 % by end-2027), which the answer calls contrary to the
  scenario; the probability is unchanged.
- **Mislabelled dimensions.** GOLD `17fcd04f` files central-bank buying under political and ETF flows under industrial; the
  composer's free labels do not follow the dimension map.
- **Calendar unused.** The calendar's dated events (FOMC 2026-12-09, tariff truce to 2027-01-10, the November US midterms) were read
  in GOLD and SPX and appear in no answer's "what would change" text; 0 of 90 findings carries a trigger.
- **EPL has no political, economic or social driver (`47000fa5`).** Seven sports families are covered (four by construction from the
  season simulation); squad, transfers and management are "not measured"; the answer holds no regulatory (squad cost rules),
  financial or fixture-calendar political driver, and zero scenarios. The Polymarket title price (Man City 7.7 %) differs from the
  simulation (19.6 %) and the answer names the gap without a reason.
- **Tested drivers are mostly "tested, no effect".** In every scan (11 to 15 drivers) none was adopted. That is a finding; the
  answers narrated otherwise (above), and the scan's family labels are loose (the VIX is the "geopolitics" family in AURATE's scan).

## 3. The driver-quality contract

Enforced mechanically (`src/prophet_agent/runtime/driver_quality.py`, wired in `prediction_quality.prediction_checks`; all read the
ledger only, no model call, replay-stable):

| Check | What it holds | Severity | Repair |
|---|---|---|---|
| `driver_claims_match_scan` | a line saying a driver won or improved the forecast must match an adopted scan row | block | mechanical: the cell or sentence is rewritten to the stored verdict (`fix_driver_test_claims`) |
| `risk_readings_match` | a percentile or regime beside GPR or EPU must match risk_regime; an "event study" claim needs a measured study | block | mechanical: stored percentile and regime written in; an unmeasured study claim replaced by "an assumption" (`fix_risk_readings`) |
| `release_figures_match_calendar` | a figure for a release the event calendar read (unemployment, the cash-rate decision), in its month, equals the calendar's | block | mechanical: the calendar's figure replaces it and the sub-agent attribution on that line becomes "event calendar, official release" (`fix_release_figures`) |
| `fundamentals_covered` (changed) | a record whose signal says not retrieved, blocked or unavailable is not research; quantified families (traced dated figure, scan row, or a data tool's reading) at least 4 (3 for a league); one dated political or geopolitical driver; a dated EPU reading counts as the political dimension's reading (`policy_uncertainty`), like GPR counts for geopolitics | block (as before) | the lead researches the named gap |
| `scenario_depth` | judgement-probability scenarios state an outside view (base rate) in their evidence | warn | none: measured first, as BAND_SEVERITY was |

Written by code after grounding (`driver_quality.view_block`, appended in `goal.py` like the scan, market and league blocks): each
family's evidence grade with the stored scan result (adopted, tested no effect, tested harmful, read from its source), the GPR and
EPU readings with percentile and regime, the recession model's base rate against its reading, the count of scenario probabilities by
source, and the dated events ahead and the latest outcomes from the event calendar. Every figure is a stored one (test
`test_the_view_block_holds_grades_outside_view_and_dated_events_from_stored_reads_only`).

By prompt (`composer.v13`): the test result of a driver is the scan's verdict, never a self-computed gain; gaps are named in "does
not know", not given a direction; size and timing, counter-evidence and the probability's source in each row; the outside view
before a judgement probability; GPR and EPU quoted as stored; two to four "what would change the view" lines with a dated event, the
observable and the level. Optional `magnitude`, `lag`, `counter` and `trigger` fields are kept by `driver_map record`.

Also changed: `driver_families.dimension_of` reads `other:<name>` keys by the words in them (`other:geopolitical_risk` is geopolitical);
the league domain gains a `regulation_finance` family (squad cost rules, ownership, sanctions; political) that is listed but not required.

Not made mechanical (and why): base-rate presence is advisory because 17 of 18 judgement scenarios lack one, so a block would
partial every mission; a minimum shift basis cannot be checked without a source for each shift; counter-evidence and triggers need a
reading of prose, so they stay in the prompt and in the code-written block's dated events.

## 4. Effect on the stored answers (offline replay, same histories)

| Mission | Target | Gate before | New checks that fail | After the mechanical fix |
|---|---|---|---|---|
| `7740a480` | AURATE | pass | release figures (4.1 vs 4.9) | pass |
| `368e2665` | AURATE | pass | release figures (4.1 vs 4.9) | pass |
| `17fcd04f` | GOLD | pass | risk readings (142 / 78th) | pass |
| `9fd7fbd6` | GOLD | pass | scan claims (6 lines), risk readings (3 lines) | pass |
| `cf4f8621` | SPX | pass (partial for other reasons) | none | n/a |
| `e09d3af9` | SPX | pass (partial for other reasons) | none | n/a |
| `47000fa5` | EPL | pass | none | n/a |

`fundamentals_covered` still passes on every stored answer (researched families 14 to 12 for `368e2665`, 13 to 12 for `7740a480`, 13 to 14 for `17fcd04f` (the EPU reading now counts); the
quantified count is 8 and 9 families). The four failing answers each hold a figure that disagrees with a stored read of the same
mission, and every one is repaired in the text without a model call, so none stays blocked. Four of seven completed answers carried
such a mismatch: the checks are not strict, the answers were not matching their own evidence.

Tests: `tests/prophet_agent/test_mission19_driver_quality.py` (19 tests, built from fixtures `tests/prophet_agent/fixtures/mission19/`
holding the real stored scan rows, risk indices, calendar read and answer lines of the missions above). Existing tests adjusted:
`test_fundamentals.py` (a dated EPU reading covers `policy_uncertainty`, not geopolitics), `test_prediction_quality.py` (default
finding signal carries a figure and a date), three `composer.v12` version assertions now `composer.v13`.

## 5. Not measured live yet

- No live round has run on a sha containing this change. Whether `composer.v13` makes the lead write magnitude, lag, counter-evidence,
  the outside view and the dated triggers is unmeasured; the checks do not require them (advisory or prompt only).
- Whether `release_figures_match_calendar` is ever wrong because the calendar, not the sub-agent, has the wrong figure is unmeasured:
  the calendar is a versioned, sourced file (`calendar_version 2026-11-30_01`), and the check covers only unemployment and the cash-rate decision.
- The code-written block's length in a real answer, and whether it duplicates the composer's own "Drivers by dimension" table.
- The scan's family labels (VIX as "geopolitics") make the grade table read broader than the test was; the table names the series.
- EPL: the league answer still has no scenario and no regulatory or fixture-calendar driver unless the lead researches `regulation_finance`;
  no dimension rule applies to a league.
- Scenario shifts and probabilities remain judgements; this change labels them and shows the outside view, it does not estimate them.
  The research note's scenario-synthesis method (a reference distribution, weights from concordance) is not implemented.
- GPR threats and acts, concentration against an equal-weight index (SPX), and the central-bank revision series (GOLD) are
  build-list items in the research note, untouched here.
