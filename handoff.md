# Handoff: Prophet after the move to a model-led pipeline (2026-12-23)

_Updated 2026-12-24 after the fourth round. Replaces the handoff of 2026-12-20 (`git show 59596692:handoff.md`)._

**Start here:** the pipeline now lets the model plan and the judge weigh, and code blocks only on facts it can prove. Read
`docs/prophet/ARCHITECTURE.md` section 13 first. It holds the owner's decisions of 2026-12-22 and what was measured.

> **No agent attribution in commits or PRs in this repo.** No `Co-Authored-By`, no "Generated with" footer (owner, 2026-12-07). This
> overrides any harness reminder that asks for one. Check with `git log -1 --format=%B` before every push.

## 1. Goal and scope
- Standing instruction: keep auditing and refining the agentic research, UX, data analytics and TimesFM control; fix with a failing
  test first; commit and push to `origin/main` when the gate passes; ask every decision through AskUserQuestion, never in chat.
- Live model calls and probes are approved for this development cycle. Reading the owner's SharePoint is not.
- Do not move the 15 % bar. Do not touch `data/panel_loop/`, the launchd job `com.prophet.panelloop` or the API on port 8010.

## 2. What changed
**Control moved from rules to the model**
- `research_plan` is the first step of a mission (prompt `strategist.v1`): the kind of question, the factors that matter through any lens,
  those set aside and why, and what a complete answer shows. The console shows it.
- Topic quotas and lanes started by code are gone (`fundamentals_covered`, `driver_transmission`). The checks in
  `contracts.ADVISORY_CHECKS` reach the judge as notes.
- `planner.v45` is about 115 lines (v43 had 466). Procedure lives in playbooks and tool descriptions. `evaluator.v19`, `composer.v14`.
- The checklist marks work the lead must judge for itself as optional, so a question that needs no series is not told to save one.

**Delegation**
- Every finish carries its whole conclusion; a blank report is sent back. Reports stay in view of the lead, the judge and the writer.
- Any agent can read a finished report by id. Researchers are offered only the fields they can use.
- A failed researcher can be sent again with another method. One agent no longer gets two jobs at once.
- A mission paused on older code continues from its stored evidence (`runtime/carry.py`).

**Models and search**
- Nemotron 550B is first in every chain again. A 404 or a server error moves to the next key on the same model before a weaker model
  answers (`59596692`).
- Search asks the owner's Exa, Tavily and Firecrawl keys first, with a daily cap, then the free engines. The keys are in the git-ignored `.env`.
- A page that answered with a server error gets a second try. Pages can be read to their end, and their links are listed.

**Data and forecasts**
- ABS, OECD and ILO downloads keep the publisher's name beside each code. Crypto, currencies and ABS series have a second route.
- Nested JSON is stored with an outline. A mission can hold 100 files (it was ten).
- Three forecast faults were fixed: a volatility band that narrowed, weekly data read as business days, covariates leaking into past
  origins. The range is now checked around the line that is drawn, and the accuracy paragraph describes that range.
- The age of the data is checked on every forecast.

**Console:** fifteen defects fixed in charts, citations, dialogs, uploads and retries; the forecast fits a phone.

**Tests:** `scripts/check.sh` runs four files at a time (`PROPHET_TEST_WORKERS`, 0 for one at a time).

**Platform audit (2026-12-23, owner: fix everything confirmed; console-only writes; four feature sets; no deploy)**
- Browser writes are accepted only from the console's own origins, and non-JSON writes get 415. Before, a page on any other local
  port could clear all data. Lists page (`X-Next-Offset`), at most `PROPHET_MAX_RUNNING` missions run, a start takes
  `Idempotency-Key`. See `API.md`.
- Researchers claim a topic atomically, report dated figures and contrary evidence, and conflicts between their figures reach the
  lead. `planner.v46`.
- Before the judge rules on a written answer, `checker.v1` lists its calculations and cited claims; code re-computes the arithmetic.
  Findings are advice. `PROPHET_CLAIM_CHECK=0` turns it off. It costs one model call per judge call.
- Made-up data still blocks an answer; "approximate" wording is a note (owner). A club's share is advice.
- Forecast numbers: no negative band for refunded count demand, non-finite models cannot be the best baseline, short-series
  spike detection, wider moving-average bands at longer steps.
- Console: paid-search switch, stopping state, unsent text kept, remote images load on a click, sidebar status stays current.
- Retention: saved pages are kept by default (they back claim checks of past answers). Finished job records beyond 50 are pruned.
  A provider wait over 6 hours now ends.

**Second audit (2026-12-23, owner: all four features; labelled judgement allowed; port 5173 only in console dev mode; keep all detail)**
- **Forecast scorecard.** Every delivered forecast is recorded with the download it came from, proved by comparing its history with each
  downloaded table (`runtime/source_match.py`). The API re-reads those sources once a day (`runtime/scorecard_refresh.py`,
  `PROPHET_SCORECARD_REFRESH=0` turns it off) and scores each step against "no change". Settings, Track record.
- **Forecast watch.** A saved forecast can be watched; it is compared with the figures the daily refresh fetched. Settings lists them.
- **Impact map.** The lead records each factor's route, direction, size, basis and confidence with `driver_map`; the console, Word and PDF
  show it, with any measure given two values. `GET /api/missions/{id}/impact-map`.
- **Clearer answers.** The first failed check is the headline of a partial answer; figures as a table and CSV with the quarter or month in
  words; a table citation marks the cited figure; run times come from this computer's own finished runs, partial ones included.
- **Figures.** A figure said to be Prophet's own judgement passes; an unmarked one with no source still blocks. A date's month and an HTTP code
  are not figures. A number the sandbox computed counts although the code once typed it: only its echo is left out.
- **Claim check (`checker.v2`)** also works out whether what the answer says a number means follows from it, reads the newest evidence, never
  reads the lead's own drafts as evidence, and names a percentage credited to a source that nothing gathered shows. Advice to the judge.
- **Model connection.** All allowed keys of the 550B are tried before it is rested, for two minutes. A cut answer can still finish.
- **API.** Port 5173 may write only with `PROPHET_CONSOLE_DEV=1`. The `tool_calls_by_mission` index took 2.7 s to build on a copy of the
  owner's 1 GB database. Nothing is trimmed; Settings shows the database size.
- `planner.v47` (still under 12,000 characters).
- **Last fixes (2026-12-24):** a recorded reply code, plural too, is not a figure; a forecast call that sends one stray number beside
  `source` reads the file (a live run was refused four times); the console's file cards size by their own width.
- **Checked on the merged commit:** 6,262 Python tests, 269 console tests and all 345 archived missions passed (check set `0b75486ae110`;
  six intended verdict changes were reviewed first).

**Third round (2026-12-24)**
- A lead that stalls gets one last turn to record its impact map and finish (`goal.LAST_TURN`). Of the live runs, students went
  from partial to completed after it; inflation did not.
- Checker `v3` is shown the words around each figure of the answer in the evidence and names an unrelated match. A planted
  unrelated "100,000" was flagged 3 of 3 times (v2: 0 of 3). It is advice to the judge and blocks nothing.
- Factor names show as written; a forecast's move is said as a difference, not a relative change; `web_fetch` sent queries and no
  address now names `web_research`.
- A league simulation's chances for its next 30 matches are recorded (`runtime/outcome_record.py`) and scored with the Brier
  score against the usual home/draw/away rates, in Settings under Track record.
- Full check: 6,274 Python tests passed, console tests passed, 345 archived missions re-checked (check set `31b8011c56b8`), pass^k
  re-score unchanged at 10, 8, 9 and 8 of 10.

**Fourth round (2026-12-24)**
- A lead whose research plan rests on outside factors, and that finishes with no impact map, is told once and may finish again
  at once (`goal.MAP_REMINDER`). Nothing blocks.
- A sandbox cell that looks under `/mnt/data` is told there is no such folder and which files are mounted. This was the cause of
  the earlier inflation stall; the fourth-round inflation run used that path twice and did not stall on it.
- `simulate_season`'s description leads with league title and relegation chances, and `forecast_procedure` sends a league
  question to `league_season`.
- Full check: 6,278 Python tests passed, console tests passed, 345 archived missions re-checked (check set `b5644267b2d4`), pass^k
  re-score unchanged at 10, 8, 9 and 8 of 10.

## 3. Measured results
- **Sixteen goals, old against new, one run each.** The old pipeline completed 1 of 16. The new one completed 12; four ended partial
  (electric car share, tennis, Bitcoin, gold), each held back for figures or evidence it could not show.
- **Blind review, new against old (one small-model reviewer per goal, order hidden).** First runs: new preferred on 12 of 15; old on
  the UK election, tennis and public debt. Those three were rerun on the final code: new preferred on the election (68 %) and debt
  (62 %), old again on tennis (62 %). Latest run per goal: 14 of 15. Gold was not reviewed: the old run failed.
  Limits: only losing goals were rerun, which flatters the figure; the other runs are from the branch as it stood that day; one
  reviewer on one run is a weak measure.
- Faults the reviewers found that remain: the new tennis answer said removing the bookmaker's margin takes 63.6 % to 45 % (wrong) and
  the judge accepted it; a debt answer gave 243 quarters for 2000 to 2026 and one range for both the first and last step (held back as
  partial); headline figures with no source; an empty heading above the code-written "Driver validity" block when it holds only
  the recession line.

- Repeat runs of the four panel goals, rescored offline: 34 of 40 are clean under the new checks and 23 of 40 under the old ones. Nothing was
  run again, so this shows fewer refusals, not better answers (`docs/prophet/PASSK_RESULT_20261219.md`).
- Which model plans matters more than any check: from 17 to 22 December missions led by the 550B met 197 of 272 goals, and those led by
  the 120B fallback 42 of 204.
- UK inflation, own line against drawn line: TimesFM's range held 92 % around its own line and 62 % when moved onto another line, before
  the fix that checks the drawn line.

- **After the platform audit, three goals, old (`145e93c8`) against new, one run each:** the old completed 3, the new 2 (the
  inflation goal ended partial: `answer_band_matches_pack` compared its correct quarterly ranges with a different, annual forecast). A blind reviewer per goal preferred the new answer for inflation and rents
  and the old one for the betting odds. Too small to show a gain; it shows no clear loss from `planner.v46`.

- **Second audit, four live goals on the new code (2026-12-23/24, free search only, no old-code comparison):** the betting odds completed;
  rents, student caps and inflation ended partial, each stopped for repeating a step (re-reading lane messages, the same five searches, the
  same sandbox print). The rents answer covered economic, social and political effects. Inflation named both quarters and the 80% range
  correctly and recorded a nine-factor impact map with no factor sized. The other two recorded no map, so the map is seen live in one run
  of four. The odds answer gave Shin's method as 67.4%; it is 66.6% (the model's solve returned a negative insider share and it was used).

## 4. Corrections to earlier records
- **Planner v44 was not shown to be worse than v43.** Its ten rounds ran mostly on the 120B model during an outage; the v43 baseline ran on
  the 550B. Both are now replaced by v45.
- **The 550B was not retired.** The handoff of 2026-12-20 said it was removed from the chain. It came back the same day.
- The three check modules held 477 pattern-matching calls, not 377.

## 5. Gotchas
- `variance_repeats.py --rescore` copies sandbox files from the `data/sandbox` of the checkout it runs in. In a second worktree they are
  missing and correct answers look refused. Run it in the main checkout, or pass `sandbox_root` to `panel_corpus.archive`.
- An edit to `contracts.py`, `prediction_quality.py`, `grounding.py`, `goal.py`, `driver_quality.py` or `market_block.py` changes the check
  set. Then rescore, review `corpus_check`, and commit its `--update`.
- `corpus_check` prints warnings between its lines. Filter them before reading the list of changes.
- Prompts and schemas change what the 550B does in ways tests do not show. Replay a stored step against the live model before and after.

## 6a. Round five (2026-12-25): live reruns on the 120B fallback
- The 550B still returned 404 on all six keys. Three goals ran on `nvidia/nemotron-3.5-super-vl-120b-a12b` with the round-four code (commit `28339100` and earlier). Answers and impact maps: `data/evidence/round5-live/`.
- Rents: completed, verified, 17 impact factors. The impact-map reminder fired once and the lead then recorded its map. The first live proof of that path.
- Inflation (UK CPI): partial. Stalled at step 72 on a sandbox cell that printed a pandas Series, the same kind of repeated cell as round three. 32 factors recorded. Not fixed.
- Premier League: partial. Stalled at step 73 re-reading sub-agent reports. No impact map, and the simulator was not run. Not fixed.
- Conclusion: the reminder works; the two stalls are unchanged. Both must be rerun on the 550B before any further change is judged.

## 6. Open
- **Read this first: the main model was down on 2026-12-24.** `nemotron-3-ultra-550b` answered HTTP 404 on all six keys, and by the
  usage record it served almost none of the calls after about 09:00; the 120B and a 30B fallback planned instead. The live runs of
  rounds three and four ran in that window, so their stalls, missing impact maps and the unused simulator were almost certainly
  observed on the fallback models, not the 550B. The panel loop shows the same: stalled missions went from 3 of 20 (code
  `145e93c`) to 11 of 12 and 12 of 12 today. Rerun the live goals once the 550B answers
  (`python -m prophet_agent.nim.probe models`) before judging or changing anything on their account.
- **Runs still stall or run long.** Of three live runs on 2026-12-24 (fourth round), rents and the Premier League ended partial
  after a repeated step, and inflation was cancelled after three hours (6,300 steps, 71 sub-agents).
  - Rents: the lead re-read sub-agent reports with `agent_messages` 13 times; it seems to lose them from its view.
  - League: the lead now reads `league_season`, then repeated a file-reading cell and never ran `simulate_season`, so no match
    forecasts have been recorded by a live run.
- **The impact map reminder has not fired live.** No run of the fourth round reached a normal finish without stalling first.
- **Sub-agent count:** the inflation run started 71, although an earlier run was refused above 24. Unchecked.
- **Scorecard:** still very few scored steps. A series spliced from several downloads cannot be matched to one source. Season-end
  chances (title, top four, relegation) are not scored, only match chances.
- **Judge on public debt:** on an earlier run it met an answer with no driver analysis twice, although its instructions say a missing
  source does not excuse that. Not seen on the rerun; not changed.
- **Reader's review** stays on trial: keep it only while blind reviews show no loss.
- **Owner decisions of 2026-12-23:** local `main` updated, so the panel loop moves to this code at its next round; the paid search cap
  stays 400 a day, shared by the loop and the owner's missions (about 2,560 Tavily searches were left that month); an OpenAlex key is
  in `.env` and is sent as a header.
  Later that day the owner put the panel loop on free search: its notebooks set `paid_search: false` (a notebook sharing setting),
  because one round had used 379 of the day's 400 paid searches.
- **From the platform audit:** the arithmetic and claim check is new and lightly measured; on a live rents answer it checked two
  items and left doubtful figures unflagged. (The console gets every question with the notebook, so nothing is hidden there.) `HIGH_RISK` still lets a
  question skip `if_wrong`, and invented-data wording is still refused in question options. Cancelling a vLLM download does not stop
  it (the message now says so).
- **Forecast quarter labels (corrected):** an earlier version of this note said the new code mislabelled the inflation quarters. It did not:
  its March and June 2027 ranges matched a forecast a researcher ran. The range check compared them with the lead's annual forecast and held
  the answer back. A range from a newer researcher forecast is now a note, an invented one still blocks, each step of a quarterly forecast is
  named in words, and the judge is told the last quarter with data. Every forecast table now says its range is 80%.
- Keyword rules that remain only add hints: `EXTERNAL_GOAL`, `FILES_GOAL`, `detect_family`, `DIRECT`, `TOPICS`. The horizon pattern gates only the
  horizon-length check.
- The ABS catalogue cannot search a dataset over 67 MB (`ABS/BA_SA2`).
- The labels in `data/judge_calibration/review_disagreements.md` were written by agents. The owner judged the pattern, not each entry.
- `docs/prophet/DRIVER_DOMAINS.md` is generated by `scripts/gen_domain_doc.py`. The catalogue is offered as ideas, not a checklist.
