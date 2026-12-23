# Handoff: Prophet after the move to a model-led pipeline (2026-12-23)

## PAUSED (2026-12-23, 23:05): wait for the owner to say CONTINUE

**Start here:** the second audit round is built on branch `round2` and is **not merged into `main`**. Do nothing until the owner says
CONTINUE. Then fix the two failing tests below, run the full check, and merge. `main` still runs the first audit round.

**State**
- Branch `round2` (pushed to origin as a backup), worktree `data/round2_work/r2`. Its last code commit is marked WIP.
- **WIP, 2 of 14 tests fail** in `tests/prophet_agent/test_no_shadowed_patterns.py` (`test_a_bare_reply_code_the_run_recorded_is_not_a_figure`,
  the "trade pages 404" and "oddschecker 403" cases). The rule is `_is_reply_code` in `src/prophet_agent/runtime/grounding.py`; why it
  misses these two is not yet known. The same commit merges two `_HTTP_STATUS` patterns, where the later had replaced the earlier.
- Archived missions, 345 checked at `d851d8e2`: 19 differ from the expectations. `answer_market_price no longer blocks` (5 lines) is intended.
  The added 403/404 figures in 14 missions are the fault above. "+400" in `20261213-074406/GOLD` is a correct catch ("~400 t/year" had
  only matched an HTTP 400). Recheck just these with `PYTHONPATH=src .venv/bin/python -W ignore ../recheck.py` from the worktree (80 s).
- Python tests: 6,225 passed and 2 failed at `609e4b30`; both failures were in the tests and are fixed. **No full run has finished on a later
  commit.** Console tests: 269 passed at `2649bbed`; one layout class changed since, typecheck and build passed.
- Live missions on an isolated server (port 8016, preview entry `prophet-r2`, data in `data/round2_work/home`): betting odds completed with
  correct margin arithmetic. Rents, student caps and inflation were still running. `data/round2_work/live_goals.py` polls them, writes
  `live/<name>.json` and `live/run.log`, and gives up about 01:02. Ids are in `live/ids.json`; running it again resumes the same missions.
  They use the owner's NVIDIA keys, free search only.
- Checked in the browser: track record with real scores, the offline fix, the sub-agent list. **Not checked:** impact map with real factors (no
  live mission has recorded one yet), month names in the forecast table, table citations, HTML preview, stop notice.

**On CONTINUE**
1. Fix the two tests, then rerun `recheck.py`; only the intended changes should remain.
2. Read the three live answers: quarter names, the range called 80%, labelled judgement, and whether an impact map was recorded. If none was,
   find out why before calling that feature done.
3. Finish the browser checks (restart the server first: it runs code from `ed876d7a` or earlier).
4. `bash data/round2_work/gate.sh <commit> <label>` runs all three parts at once and writes `gate_<label>.done`. The archive part took 30 minutes.
5. The check set changed: update `tests/prophet_agent/corpus_expectations.json` for the 345 reviewed missions only, rescore the stored repeat runs
   and add a line to `docs/prophet/PASSK_RESULT_20261219.md`.
6. Fast-forward local `main` to `round2`, check for attribution lines, push, and see that the panel loop and port 8010 pick it up.
7. Record iteration 2 in `.goal-loop/platform-audit-20261223.jsonl` and run `decide`.
8. Clean up: stop `prophet-r2`; `git checkout -- .claude/launch.json` (the only change is that entry); delete `data/round2_work`, which holds a copy
   of `.env` (unlink its symlinks and remove its two worktrees first); delete branches `round2`, `r2-transport`, `r2-api`, `r2-console`,
   `r2-scorecard`, `r2-impact`, `period-labels`; remove this section. Leave the other worktrees alone.

**Traps**
- The scratch folder is wiped by a restart; keep work in `data/round2_work`. The laptop shut down once this round and lost two worktrees.
- Moving local `main` makes the panel loop restart port 8010 at its next round, so move it only after the full check passes.

Everything below describes `round2`, not `main`.

_Replaces the handoff of 2026-12-20 (`git show 59596692:handoff.md`)._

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

## 6. Open
- **Scorecard:** two steps scored so far (gold, Australian unemployment), both worse than "no change"; far too few to judge. The 1,164 rows from
  before this round carry no source, so only the five panel readers score them. Premier League forecasts are not recorded, and probabilities
  get no Brier score. A series spliced from several downloads cannot be matched to one source.
- **Judge on public debt:** on an earlier run it met an answer with no driver analysis twice, although its instructions say a missing
  source does not excuse that. Not seen on the rerun; not changed.
- **Figure check:** a number counts as supported when it appears anywhere in the research, so "100,000" passed because an unrelated
  programme carries that name.
- **Reader's review** stays on trial: keep it only while blind reviews show no loss.
- **Owner decisions of 2026-12-23:** local `main` updated, so the panel loop moves to this code at its next round; the paid search cap
  stays 400 a day, shared by the loop and the owner's missions (about 2,560 Tavily searches were left that month); an OpenAlex key is
  in `.env` and is sent as a header.
  Later that day the owner put the panel loop on free search: its notebooks set `paid_search: false` (a notebook sharing setting),
  because one round had used 379 of the day's 400 paid searches.
- **From the platform audit:** the arithmetic and claim check is new and lightly measured; on a live rents answer it checked two
  items and left doubtful figures unflagged. The console does not page through a notebook's questions. `HIGH_RISK` still lets a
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
