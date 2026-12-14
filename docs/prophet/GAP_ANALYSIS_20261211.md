# Gap and defect analysis, 11 December 2026

Scope: the forecasting agent (panel missions, grounding and contracts), the chat assistant (API in `src/prophet_agent/api/`,
web app in `web/src/`), and the research integrations. Sources: the open items in `AUDIT_20261209.md`; a code audit of the
25-item roadmap in `reports/Enterprise chat assistant features.md` (read-only, code and tests, the app not run); and two new
research notes in `research_notes/Forecasting assistant products 2026/`. `console/` is no longer used (no tracked files since
2026-11-20); `web/` is the current front end. AXION SharePoint was not consulted.

State at the start: five consecutive 4 of 4 panel rounds (115334 to 145029), ship gate met on 9ad398c.

## 1. Forecasting agent: open audit items

| Item | Gap | Status after this pass |
|---|---|---|
| E7 | `_team_probabilities` skipped a whole line saying "any other side", so a wrong figure for the club named on it passed; the shift-date check skipped any sentence with "would", "should" or "assuming", even a reported finding; `misdated_figures` read "4,350 on 2026-11-30" as 350 (the thousands group was dropped), which could refuse a correct answer; `_tool_saved_series` kept a re-saved file in its first position, so it could fall outside the newest six | Fixed with tests (`test_e7_repairs.py`) |
| B4 | No meeting-by-meeting view of the cash rate. Owner decision 2026-12-14: no forecast-side table; the market block's per-meeting prices stand as the meeting view. The stage-1 blocker (no 2027 schedule) is gone: the RBA page lists 2027 and 2028, and the calendar already held the 2027 dates, matching it | Stage 2, market side: `market_benchmark` au_cash_rate lists each scheduled decision within six months with its implied move and an error margin. Measured live on F1 to 2026-12-10: the bank bill to OIS spread moves 30 to 52 bp between its 10th and 90th percentiles, and the month-0-1 forward sat 14 bp under the target with no meeting in that month, so February's -11 bp and March's +20 bp are inside the error (39 and 73 bp) and are marked unclear rather than read as a 43 % cut and an 80 % hike. The bank bill curve cannot price single meetings; a per-meeting market (prediction markets) can. The forecast-side meeting table is not built |
| C3 | A scenario's sign and size are not checked against the evidence it cites | Sign: advisory check `scenario_sign_consistent` (warn) from 2026-12-14, on explicit market-direction words only (bearish, bullish, headwind, tailwind, negative for, positive for). Measured on 285 stored missions: 4,045 scenarios, 17 with any such word, none against their shift sign, so no false flags and little coverage. Size is not checked |
| C4 | Model and market recession probabilities are not reconciled | Triaged on 2026-12-09: the market block shows both; no change |
| C5, A6 | A measured dimension left out; a method described but not run | Not reproduced in round 174751; watch |
| D5 | Analysis starts late (first backtest at minutes 52 to 82) | Owner decision 2026-12-14: keep the approved order (no change) |
| B2 | The centre adds little over the best simple rule | Measured and reported in each answer's accuracy paragraph; the 15 % bar is not met and is not moved |

## 2. Chat assistant: defects found in code

Fixed in this pass: D1 to D7 and D9 to D12, with tests for the API side (`test_gap_20261211_chat.py`) and a browser check of
the needs-you list (paused runs now listed with their reason; long titles clipped). D8 (whole-notebook polling) is fixed for transfer and re-render (2026-12-14; see section 2 table); DB reads per poll are unchanged.

| # | Where | Failure | Severity |
|---|---|---|---|
| D1 | `api/app.py` `list_artifacts` | reads the shared SQLite connection without `store.lock`; overlapping a mission's write can raise and return 500; an unknown mission returns `[]`, not 404 | High |
| D2 | `api/chat_features.py` `Suggestions._cache` | never trimmed; every new (mission, updated) key starts a model call, so memory grows and a rename or pin costs a call | Medium |
| D3 | `api/chat_features.py` suggestions guard | checks `"waiting"`, the status is `"waiting_user"`: suggestions are made for an unfinished answer | Medium |
| D4 | `api/chat_features.py` `needs_you` | lists `waiting_user` only; runs paused at `checkpoint` or `budget_exhausted` also need the person | Medium |
| D5 | `web/src/components/NeedsYou.tsx` | errors swallowed; stale items stay with no message | Low |
| D6 | `web/src/components/SelectionActions.tsx` | a failed "Flag as wrong" is announced to screen readers only; the server's reason is dropped | Medium |
| D7 | `web/src/components/NotebookView.tsx` | the queued question lives in localStorage and is sent by every open tab: duplicate turns | Medium |
| D8 | `web/src/lib/useNotebook.ts` | re-fetches the whole notebook every 2 s while a turn runs, with no cursor | Medium. Fixed 2026-12-14: the notebook GET returns a `version` digest and, given `since`, answers `{unchanged, version}` while nothing changed; the client sends its version, skips unchanged re-renders and backs off from 2 s to 8 s (`test_notebook_version.py`, 3 tests; `pollDelay.ts`, 3 tests). The database reads per poll are unchanged; a change feed would need a touch wherever a source or turn changes. Not browser-verified |
| D9 | `web/src/components/Turn.tsx` `CompareRuns` | refreshes on status, which never changes for a finished answer: a re-run never appears | Low |
| D10 | `web/src/components/Turn.tsx` copy | a failed copy shows nothing | Low |
| D11 | `api/service.py` `list` | fixed `LIMIT 20`, no paging: older quick forecasts vanish from the sidebar | Medium |
| D12 | `api/chat_features.py` `mission_markdown` | the export promises the files with their sha256 and writes none | Low |

Found in a live quick answer (mission 708a249b, 2026-12-11, "What did the RBA decide at its December 2026 meeting?"): the
answer was right and cited the RBA's release first, but "The decision was unanimous" cited a preview page dated 2026-11-30,
before the 8 December decision; the ABC report it also listed (2026-12-08) carries the fact. A source dated before an event
cannot report its outcome. D13, fixed: `early_citations` notes a citation dated before the event its sentence reports (the
sentence's own date, or the one before it; sentences about what comes next or came before are skipped), the answer is then
partial, and the prompt says a source dated before an event cannot report it.

Live checks of the fix (six questions, 2026-12-11) found three more, all fixed:

| # | Found | Fix |
|---|---|---|
| D14 | The first wording of the date rule made the model refuse the Fed's December decision: it guessed the meeting came after a page dated on the decision day | The rule now says a source on the event day or later can report it, and not to assume a date the sources do not give |
| D15 | A reply that said "the sources do not contain the decision" while citing the pages it read was marked met | A reply opening that way is not_met, and gets no date note |
| D16 | The page headlined "Fed raises rates" was not used: its passages were the live blog's dot-plot commentary (the opt-in reranker picked the same passages) | Each source's headline is quoted as evidence in the prompt and counted for the figure check; the re-run answered from it |
| D17 | "released 19 November 2026" reported 19 as an unverified figure | A written date equal to a source's own date is not checked as a figure |

After the fixes: RBA December decision met, no unanimous claim; Fed December decision met from the headline; ABS
unemployment met with no false flag; US CPI and last week's gold close met, each cited to dated pages.

## 3. Chat assistant: roadmap coverage

4 built (command palette and shortcut sheet; elapsed and typical time; re-run on another model and compare; temporary
chats), 13 partial, 8 missing. The partial items with the most user value, in the roadmap's order:

- Stop keeps partial results: built 2026-12-11. A stopped run keeps the draft it was writing, labelled unchecked, with no
  follow-up suggestions built on it; a quick answer finished as Stop was pressed is kept, labelled as complete and checked.
  A run stopped before it wrote anything keeps only its steps, as before.
- Notifications: only for the run on screen, and not for "could not start", stopped or interrupted.
- Usage: no threshold warnings, and a spent token budget fails the call instead of pausing to ask.
- Citations are URL-level; tools return no row ranges or passages to anchor.
- Steering: one queued question in the browser only. Closed 2026-12-14: a note the planner has not read can be edited or withdrawn (API routes PATCH and DELETE on the note; a read note is refused with 409); the console shows Edit and Withdraw on it. Browser-checked 2026-12-14 on a scratch paused run: edit saved, withdraw removed the note, a read note showed no controls, and the API refused a change or withdrawal of a read note (409).
- Audit export: built 2026-12-11. The palette (Ctrl+K, "audit") downloads the last 24 hours, 7, 30 or 90 days, or the open question's events alone, as CSV. JSON stays an API option.
- Notebook instructions: stored and used by the planner, with no screen to edit them.

Source as-of: built 2026-12-14 for uploads (each source shows "Snapshot as of <date>" and how to update it); no refresh, since an upload has no address to fetch again. Refresh for fetched sources: backend built 2026-12-14 (see "Refresh of fetched sources" below); still missing: the console button for it, editable plan as an approval gate, per-tool approval policy (first slice built 2026-12-14: a per-answer list of tools turned off, refused before they run; see "Per-answer tool list" below), artifact side panel,
in-thread branches, reviewable memory, roles and SSO, resumable streams (not needed while polling works).

## 4. Gaps against leading products (research, 11 December 2026)

Enterprise planning assistants (Pigment, Anaplan, Workday Adaptive, o9, Kinaxis, SAP, Oracle, Microsoft, Snowflake, Databricks,
QuickSight, Nixtla; vendor-stated, mostly from snippets): natural-language entry, driver explanations and scenario runs are table
stakes, and Prophet has them. Prediction intervals with a documented width control are rare (Snowflake), and an override log
with a reason was documented by none: both are places Prophet can lead.

AI forecasting systems (Metaculus FutureEval, ForecastBench, FutureSearch, Halawi et al., AIA Forecaster): the measured recipe is
a frontier model with search scaffolding, several independent runs aggregated by median or trimmed mean, and light Platt-style
calibration; Metaculus reports 86 % of Fall 2025 winners aggregated several forecasts. Market anchoring and decomposition are
not shown to help live. Platforms show a probability with its resolution criterion and date, its history, and a track record
(calibration and Brier over resolved questions, with the count behind it).

Gaps for Prophet that follow:

- G1 Track record: corrected 2026-12-11. The record already existed (Mission 11: `runtime/track_record.py`, 687 forecasts
  since 2026-11-30, and `scripts/score_track_record.py`), but nothing showed it and its scores were wrong: all nine scored
  steps were AUUNEMP months already published when the forecast was made (a pack whose data ended in February). Fixed: a
  step for a month before the one the forecast was made in is not scored and is counted instead; the newest forecast made
  before a month counts for it; GOLD is scored against the Pink Sheet column its missions forecast; `GET /api/track-record`
  and a Track record section in Settings show it. Measured on 2026-12-11: one step scored (GOLD November, made on
  30 November: outside its 10-90 range, error 369 against 304 for the unadjusted pack). Too few to earn or lose judgement
  weight; the first monthly steps for the cash rate, the S&P 500 and gold resolve at the end of December, AUUNEMP's
  November figure on 18 December. Scoring runs by hand: `PYTHONPATH=src .venv/bin/python scripts/score_track_record.py`.
- G2 One judgement run: scenario probabilities come from one planner pass; no repeated runs with a median.
- G3 Override log: a person cannot adjust a forecast with a reason that is kept and shown.
- G4 Width control: the band is fixed at 10-90 %.

## 5. Repair order for this pass

1. Integrity and correctness first: E7 (done), the chat defects D1 to D4, D6, D7, D11, D12.
2. B4 stage 2 market side (done), with a live check against the RBA's F1 table.
3. Roadmap items with high value and small cost: stop keeps a partial answer labelled; needs-you covers checkpoints and
   budgets (with D4); audit export range in the interface.
4. Larger items, each its own batch with a decision where it changes delivered numbers: G1 forecast ledger and scoring, G2
   repeated judgement runs, C3 scenario sign check, the forecast-side meeting table.

## 5. Second pass, evening of 11 December 2026

Ranked by how much each costs the person or the panel. Evidence is a stored mission, a live answer in the browser, or a scan.

| # | Gap | Evidence | Status |
|---|---|---|---|
| P1 | The lead's pre-written answer is written from scratch each time the planner finishes, without the figures the evaluator refused, so an invented figure comes back every time and the mission stalls partial | AURATE e699818c (round 180115): "Energy index 112.3, Metals 118.5" in five pre-written answers, once swapped; EPL 1029a587's Brier "0.6539" is the same pattern | Fixed: a pre-written answer whose figures no call printed is rewritten once, told which figures to remove, before it is judged (`goal._prewrite`, `test_r180115_prewrite.py`). Lines are not dropped from the lead's answer: the owner's 7 December rule covers lanes only |
| P2 | Quick-answer sources are an ordered Markdown list, which renumbers from its first item, so a reply citing [6] pointed at item 3 on screen; "[1]–[5]" counted only 1 and 5 as cited | Live RBA question, 21:10 | Fixed: each source is a bullet with its own number; ranges are expanded (`cited_numbers`) |
| P3 | A partial quick answer was explained as figures "not traced to the analysis results … worked out from the files" | Live Fed question, 21:20 | Fixed: quick answers say the figure was not found in the cited sources and point to the sources or a full run |
| P4 | A dropped connection showed the browser's own text ("Failed to fetch", "Load failed") | Simulated in the browser | Fixed: shown as "Can't reach Prophet. Check your connection and try again."; the question stays in the box (checked) |
| P5 | The render-safety scan flagged the Mermaid diagram's `dangerouslySetInnerHTML` | `render_safety_scan.py`: 1 high | Reviewed: Mermaid builds the SVG in strict mode (labels escaped, click handlers dropped, DOMPurify over the output); marked with its reason, the scan is clean |
| P6 | The panel loop and its API stopped with the session at 19:02; the four missions of round 20261211-190227 stay "running" in the database | `loop.log`, `missions` table | Loop restarted at 21:04 on 6971b2c. The API marks orphaned running missions interrupted on start and does not resume them |
| P7 | A thin, incoherent prediction-market row was quoted as a market price (SPX 84f395fb, "8,400–8,599.99 (12.0%)", volume 1,299) | Round 180115 | Fixed: a range price no liquid row carries is taken out (never replaced), noted as thinly traded when that is why. Replayed on the stored SPX answer, its only failed check clears |
| P8 | Driver sizes cited to a page that does not print them (EPL 1029a587) | Round 180115 | Refused correctly. Open: same family as driver_transmission failures when FreeRouter search is spent. 2026-12-14: traced to search quality, not a fault in the fallback (see P9); needs a retrieval evaluation |
| P9 | Quick answers depend on search quality: with the FreeRouter search budget spent, the RBA December decision was "not in the sources" where the same question was answered correctly at midday | Live, 21:10 vs 13:00 | Open; the honest "not found" is the right outcome when the sources lack it  2026-12-14: the fallback is in place (FreeRouter is tried last in fallback mode, so a spent budget falls through to the default backends); the miss comes from what those backends return, so closing it needs a retrieval evaluation with a labelled question set, which is the owner's decision (scope: `docs/prophet/SEARCH_QUALITY_EVAL_SCOPE.md`) |

Still open from earlier (updated 2026-12-14): G2 (repeated judgement runs with a median), notifications for runs not on
screen: could-not-start notices (decided 2026-12-14, not built; see the section below), passage-level citations, the cap pause (needs a decision), G2 (needs a decision), P8 and P9 (search quality). Closed since: usage threshold warning at 80 % (roadmap item 6, popover note), D8 (notebook cursor),
C3 (advisory sign check), the forecast-side meeting table (owner: not built), editable notebook instructions (roadmap item 21:
panel in the notebook view, 2026-12-14). SharePoint was not consulted for this pass.

## 6. Third pass, late evening: the research loop held against the agentic-researcher commitments

| Commitment | Prophet today | Gap and status |
|---|---|---|
| State lives in files | Missions, steps, tool calls and answers are in the SQLite ledger; a resumed run replays stored decisions | The panel loop itself lived in a session: it stopped at 19:02 with the session (P6). Restarted detached at 21:04, it survived the next disruption at about 23:20. A launchd agent would survive a reboot too; that is persistent system configuration, so it waits for the owner |
| The instrument is frozen | The answer checks are code the agent cannot edit; the 15 % bar is fixed | None found |
| Numbers come from logs | Every figure in an answer is matched against printed tool output (`grounding.unverified`) | A saved file the printed output cut short was not read: GOLD ddd83c1e's correct scan dates 2009-11-01, 2020-04-01 and 2025-02-01 were held unverified. Fixed for the saved scan's break dates (written by the scan library, not typed by the agent). Other saved files stay out: the agent's own code can type numbers into them |
| Claims graded by evidence | Figures are labelled measured, researched or synthetic; drivers "tested" or "read, not tested" | Driver sizes must be traced to the page cited (owner rule, 2026-12-09). EPL 1029a587 cited the wrong page for a size another stored download prints. Re-pointing a citation automatically would loosen that rule; left for the owner |
| Stagnation changes the strategy | Refused finishes pivot after a set count; repeated calls are stall-detected | Repeated finishes re-wrote the same invented figures: AURATE e699818c (fixed in fb8b536) and, after the refused-finish limit, GOLD ddd83c1e's write-up composed afresh (fixed: `_without_unverified` on that path too) |
| Fan-out | Research lanes and sub-agents with their own budgets; lanes drop unprinted lines (owner rule, 2026-12-07) | None new |
| Budget-aware degradation | Search falls back from FreeRouter through Bing, Yahoo, Google, DuckDuckGo, Brave and Mojeek with cooldowns | Works; quality drops when FreeRouter is spent (P9). The honest "not found" holds |

Round 20261211-222220 on 35e75a4: 3 of 4; GOLD's partial is the two rows above (scan dates, write-up figures).
SharePoint was not consulted for this pass.

## SPX round 20261214-172927: closed, with one owner decision left

Cause: the result assembly dropped the driver-table row that stated the VIX figure, after the market check had passed, and
nothing re-ran the check. Repaired in ce24878: the final guard re-runs `add_market_sentence` on the returned text, and
`test_tidy_drops_the_table_row_that_stated_the_vix_and_the_final_guard_restores_the_figure` passes.

Closed as not a defect: `scenario_label_consistent` and `scenario_depth` are severity warn, so they never blocked delivery.
Their findings are accurate model-output quality (a judgement scenario that cites a market price without the market label; two
judgement scenarios with no base rate).

Still open, owner decision: whether the blocking checks should re-run after assembly and block. The guard covers this one
case; a general re-check is not built.

## Could-not-start notice (decided 2026-12-14, not built)

A refused start already marks the mission `failed` and returns the reason to the person who asked, so the gap is only a run
created and refused between two 15-second checks. The poll would then first see it already failed. Announcing it needs a
created-time field the list does not carry, because otherwise an old failed run that re-enters the 20-item list would be
announced as new. The gain is small against that false-alarm risk, so it is not built.

## Refresh of fetched sources (decided and built 2026-12-14)

Design, chosen by Prophet rather than asked, because it follows from how fetched files are already stored:
- A fetched file keeps its source key and canonical parameters in its provenance. A refresh re-runs the same request for that
  key and those parameters, skipping the 12-hour reuse window that normally avoids a repeat download.
- The refreshed file is a new snapshot. The old file is not changed, so an answer that used it still shows the figures it
  used. The new file records `refreshed_from` in the response.
- An uploaded file has no source, so it is refused (409) with the message to upload a new copy.
- A source that does not answer returns 502 and stores nothing; the old file stays.

Built: `opendata.store.refresh_dataset` and `download_to_dataset(reuse=False)`; `POST /api/datasets/{id}/refresh` (201). Tests:
`tests/prophet_agent/opendata/test_refresh_dataset.py` (6 pass; the open-data suite is 236 passed).

Console, built 2026-12-14: a "Fetched from the source" section above a run's results lists the files its download calls
fetched (`GET /api/missions/{id}/fetched`), each with "Fetched <date>", a download link, and a Refresh button where the file can
be fetched again. A refresh shows the new snapshot beside the old one. Browser-checked on a scratch run: the section and the
button show; a refused refresh (the stored request was invalid) shows its message in an alert and stores nothing.
Open: the refusal text is the parser's own wording ("no time or date header follows the location block"), not plain English.

## Per-answer tool list (first slice of per-tool approval, built 2026-12-14)

Design, chosen by Prophet: a person can turn tools off for one answer when the question starts (`denied_tools` on
`POST /api/missions`, validated against the tool catalogue; unknown names are refused with 422). The runner refuses a call
to a turned-off tool before it is recorded: the function never runs, no ledger row is written, and the program receives
"turned off for this answer, so it was not run". The default is an empty list, so no existing answer changes.

Built: `runtime/runner.py` `denied_tools` and the check in `Runtime.call`; `service.create(denied_tools=...)`; the request field; the console control.
Tests: `tests/prophet_agent/test_tool_deny.py` (6 pass).

Not built, and recorded here so it is not mistaken for done:
- Closed 2026-12-14: the planner's tool list leaves out a turned-off tool (the goal program filters the set it is given; a
  test checks it), so the planner does not try it.
- Closed 2026-12-14, console control: the composer's "Tools" control (`web/src/components/ToolsToggle.tsx`) lists the user-facing
  tools; unchecked tools are sent as `denied_tools` with the next new forecast, and the choice is kept for the browser session.
  Disabled while quick answer is on, since quick answers use a different route. Checked: 17 tools listed; unchecking one shows
  "Tools off: 1" and stores it; the request body is covered by `web/tests/create-mission-body.test.ts`. A live send was not done:
  this scratch home has no model key, so the console stops before it sends.
- No approval step for a side-effecting call (no tool here has a side effect beyond
  network fetches and sandbox files, so no approval was needed for this slice).

## Artifact preview (roadmap item 18: scope, 2026-12-14)

What exists: each file in a run's results is a download link with its size and hash. No file can be previewed.

Decisions (made here, not asked):
- First slice: a Preview control on each Markdown, CSV, TSV and TXT file row; the preview opens under the row. Markdown uses the
  console's existing Markdown renderer (raw HTML off, sanitised). Text is shown as text and capped at 200 KB, with a note of
  the size. The whole file still downloads to the browser before it is cut; the cap limits what is shown, not what is fetched.
  Images are not previewed: a run's charts already appear inline as figures. Other types have no preview and keep the download.
- Not in the first slice: HTML (it needs a sandboxed frame and a decision on what the frame may do), the Code tab, the version
  menu, copy-as-image, and the side panel itself. Each is recorded so it is not mistaken for done. The side panel follows once
  the inline preview is checked on real runs.
- Safety: nothing from a run is executed or given script access; text is shown as text, Markdown through the existing sanitising
  renderer; the preview reads only the run's own files through the existing artifact route.

Built 2026-12-14: `web/src/lib/artifactPreview.ts` (type choice, 200 KB note; 4 tests) and the Preview control in
`web/src/components/Results.tsx`. Browser-checked on a scratch run: Markdown renders its heading, table and link and runs no
inline script; a 300 KB text file shows exactly 200 KB with the note; a CSV shows as text.

Not built: the Code tab, the version menu, copy-as-image, and the side panel. The preview is inline under the row; the side
panel follows once the inline preview has been used on real runs. HTML was built after this (see the HTML preview note below).

## Editable plan approval gate (roadmap item 5: scope, 2026-12-14)

What exists: the goal loop plans one step at a time (`_decide_plan` in `runtime/goal.py`). No whole-run plan exists before the
run starts, and no approval point. The person sees the plan only as the steps the run has taken.

Why it is not a small slice: an up-front plan needs its own planning call before any tool runs. That adds model calls to every
run it covers, and the plan has to be replayed like any other stored decision so that a resumed run reads it back.

Proposed first slice (pending the owner's answers below):
- Opt-in per question: a "Plan first" control, off by default. When on, one planning call writes a short plan (the steps it
  expects, the tools it expects to use, the figures it will produce) and the run pauses on a question card with "Approve" and
  "Edit". Edited text becomes a planner note for the first step. Approve starts the run with the plan stored.
- Replay: the plan is stored before the run moves on, so a resumed run reads it and does not ask the model again.
- Not in the first slice: plans for notebook follow-ups, plan versions, plan diffs against the final answer.

Owner decision (2026-12-14): opt-in only. The planning call and the pause happen only when the person turns Plan first on.

Built 2026-12-14 (first slice): `goal.py` `_approved_plan_context` (one stored planning call, a stored question "Approve" or
"Change it" with the plan shown, a typed change becomes context for the run); `GoalConfig.plan_first`; `plan_first` on
`POST /api/missions` and in the mission budget; the composer's Plan first switch (off by default, disabled while quick answer is
on). Tests: `tests/prophet_agent/test_plan_first.py` (4: default unchanged, pause and approval, typed change, storage); web body test.
Browser-checked: the switch turns on and is stored. Not checked in the browser: the approval card itself, since a live run needs a
model key this scratch home lacks; it uses the existing question-card path.

Not built: plans for notebook follow-ups, plan versions, and a comparison of the plan against the final answer.

## In-thread branches (roadmap item 19: scope, 2026-12-14)

What exists: every notebook turn stores `parent_turn_id`, but it is always the last turn (`api/service.py`), so the notebook is a
straight line. Fork (`POST /api/notebooks/{nid}/turns/{turn_id}/fork`) copies the notebook up to a turn into a new notebook, and
Rewind exists too (`docs/prophet/fork_rewind_copy.md`). Follow-up context is built from every live turn in order
(`notebooks.py`, the query ordered by `seq`).

What in-thread branches would change: a new turn could start from any earlier turn, so a notebook has siblings and an active
path. Follow-up context would have to read the active path, not all turns in order. That changes how every follow-up is
answered, so it is a product change, not only a UI one.

Options (for the owner to choose):
- A. Build sibling arrows: a per-notebook current leaf, a sibling switcher, follow-up context from the active path.
  Needs a migration of the notebook turn data and a test that old notebooks read the same.
- B. Keep Fork and Rewind as the way to compare alternatives. Close item 19 as covered; no migration, no context change.

Owner decision (2026-12-14): option B. Item 19 is closed as covered by Fork and Rewind. No notebook migration and no change to
how follow-ups read earlier turns.

## HTML preview (artifact preview, second slice, 2026-12-14)

Built: `.html` and `.htm` run files preview as a page. The console fetches the file (up to 2 MB, with a note if it is larger)
and shows it in an `iframe` with `srcDoc` and `sandbox=""`: no scripts run, and the page has no access to the console or the
person's session. Browser-checked on a scratch file with a script: the heading and paragraph show, and the script's text does
not appear. Why srcDoc: the artifact route sends files as attachments, so a frame that loads the route directly downloads
instead of showing the page.

## Reviewable personal memory (roadmap item 23: scope, not built, 2026-12-14)

Roadmap: Low value for a forecasting tool; L effort (extraction, review UI, deletion semantics, planner integration). Not
started. Notebook instructions (item 21, part) already exist: `notebooks.py` takes instructions and puts them into each turn's
context. A notebook-scoped memory switch would need storage and planner wiring. Decision needed before any build: whether
personal memory is wanted at all for this tool.

## Artifact side panel (roadmap item 18, first slice, 2026-12-14)

Built: Preview now opens a side panel over the right edge (not the row). The panel shows the file's name, a Download link, a
Close button, and the same preview as before (Markdown, text, or HTML in an empty-sandbox frame). It closes with Close or Escape,
and focus moves to Close when it opens. Browser-checked: the Markdown file opens with its table; Escape closes it; the HTML file
opens in its sandboxed frame.

Decision made here (not asked): the panel replaces the inline expansion, since two previews of one file would confuse the
reader. Not built: the Code tab, the version menu, copy-as-image, and a panel for images (charts already show inline).

## Artifact panel: Code tab, version menu, copy (roadmap item 18, second slice, 2026-12-15)

Built:
- Code tab: the panel's Code view shows the file's source as text (same byte limits as the preview) with a Copy source button.
- Version menu: when a mission's runs wrote the same file name, the panel lists each copy, in run order (oldest first), and
  switching resets the panel to Preview with that run's download link. Helper: `fileVersions` in `web/src/lib/artifactPreview.ts`, with tests.
- Copy image: each chart figure has a Copy image button. The picture is drawn to a canvas and copied as PNG.
- Failed copies show "Copy failed" with the browser's reason as a tooltip, on both copy buttons. A copy that fails is no longer silent.

Not verified: a successful copy. The built-in browser pane refuses clipboard writes ("Write permission denied") even after a
real click with focus, so the success path was checked only up to the write call (the image decoded, drew and encoded to PNG,
and the source text loaded). Confirm copy in a normal browser before relying on it.

Not built: the artifact side panel for images (charts stay inline), and the version menu for different missions (only runs in one mission are compared).

## G2 measurement (2026-12-15): run, measured, not delivered

Owner approved the 15-call run and chose the fresh-judgement unit. Result in `docs/prophet/JUDGEMENT_RUNS_SCOPE.md` ("Live run"): within-pass
spread at most 0.05 on probability and 5 points on shift, but fresh judgement disagreed with a stored probability in two scenarios
(stored 0.075 vs fresh 0.35; stored 0.20 vs fresh 0.10). The spread is a floor, measured at temperature 0.2 on one prompt. Option B or C
still needs the owner's decision; no delivered number has changed.

## Owner decisions on the open items (2026-12-15)

- G2 (judgement weight): direction C, record the spread and deliver one pass. Spend and frequency not yet approved; not started.
- Planner prompts: not stored now. The planner-step replay stays unmeasured.
- Panel loop: keeps running, and each new round is reviewed and recorded as it lands. The review runs on turns when this session is
  active. Unattended review would commit to main on a schedule, so it is not set up without a go-ahead.
- E2/E3 search comparison: after the E1 labels. E1 labels are the owner's to write.
- Panel review (owner, 2026-12-15): keep it manual. I review new rounds when this session is active. No unattended review is set up.

