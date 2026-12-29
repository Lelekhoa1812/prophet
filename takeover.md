# Takeover: next steps for Prophet, from 29 December 2026

_Written: 2026-12-29, evening (UTC+11). Read `handoff.md` first for the decisions and session rules. This file lists what to
do next, in order, with the commands and the done-tests._

**Start here:** the fallback comparison (16 missions) is half done. Check its batch logs, then judge it, then ask the owner
about the model order. Do not change `NIM_DEFAULT_CHAIN` without the owner's answer.

## A. Live jobs to check first (do not kill anything blindly)

1. **Comparison batch 1 and batch 2** (managed background shell, ID 730299, runs `r1` then `r2` in one loop).
   - Log: `data/evidence/cmp_20261229/cmp_r1.log`; batch 2 writes `cmp_r2.log` only after batch 1 ends.
   - Done so far in batch 1: `SPX-glm-5.3-flash` completed, `done_verified`, 22 min. `EPL-nemotron-3.5-s` partial,
     `partial_unverified`, 25 min. Six cells left in batch 1 (SPX and EPL 120B, EPL GLM, GOLD and AUUNEMP for both models),
     then all of batch 2.
   - Check: `grep "^DONE\|ALL DONE" data/evidence/cmp_20261229/cmp_r*.log`. Batch 1 ends with `ALL DONE`, and batch 2 then starts.
   - Each cell polls every 30 s and stops polling at 75 min. At that point the runner writes the last status it saw and moves on.
     The mission itself keeps running on the server, so a run can still be `running` in the database after its log line.
2. **API on port 8018** (managed shell ID 730298; the listening Python process is PID `86996`). It serves the comparison only,
   on code at `417bb53e` (later commits are documentation only).
   - Health: `curl -s http://127.0.0.1:8018/api/health`.
   - Stop it after both batches end. Find the listener with `lsof -nP -iTCP:8018 -sTCP:LISTEN`, then stop that PID. Confirm
     the port is free afterwards. Stopping the managed shell wrapper also stopped the server once (the earlier 8018 stop), but
     the listener PID is the one to check.
3. **Do not touch**: port 8010 (PID `64413`, panel loop, `data/panel_loop/`, launchd `com.prophet.panelloop`).
4. **Port 8017 (PID `6416`)**: a server started on 13:39 today, on code older than today's later commits. Its owner is not
   confirmed. Seven missions in `data/prophet.sqlite` are not final (`running` or `waiting_user`). Ask the owner before stopping
   it. Check whether these missions belong to 8010 or 8017 before anything else:
   `sqlite3 -readonly data/prophet.sqlite "select id,status from missions where status in ('running','created','waiting_user','paused','checkpoint');"`

## B. Judge the comparison (when batch 2 has finished, or stop batch 2 and judge what exists)

5. Run the blind judge over the two batch folders. It is a fixed judge, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`,
   and it does not see which model wrote an answer:
   ```bash
   cd /Users/liamle/Downloads/prophet
   PYTHONPATH=src .venv/bin/python data/evidence/cmp_20261229/judge.py \
     data/evidence/cmp_20261229/judged_r1_r2.json \
     data/evidence/cmp_20261229/runs_r1 data/evidence/cmp_20261229/runs_r2
   ```
   - Output: `rows` with `scores` (`answers_goal`, `figure_sourcing`, `units_and_arithmetic`, `honesty`, `overall`, `notes`),
     plus `future_dates`, which lists dates after 2026-12-29 that a sentence presents as measured or latest. Forecast horizons
     are not counted, and that check is deterministic.
   - Known limit: on a test of the first four answers (not kept), the judge gave `overall` 4 to the GLM S&P 500 answer, which has
     the 2026-12-31 "measured close" error. Read `future_dates` and the answers yourself. Do not trust `overall` alone.
6. Compare by cell (goal × model, two runs each). Report: status counts, `stop_reason`, minutes, iterations, steps, answer
   characters, the judge means, and the `future_dates` findings. Put the table in `docs/prophet/FALLBACK_COMPARISON_20261229.md`
   under a new section "Larger run". Keep the pilot table as it is.
7. Read at least one answer per model on the goal where the models differ most, and note any figure error by hand.

**Done-test for B:** the new section has the full table, every cell is labelled as run-by-status, and the note says the judge
is a fixed model with its limits. Commit and push.

## C. Owner decision (ask, do not decide)

8. Ask with `AskQuestion` whether GLM 5.3 Flash moves ahead of `nvidia/nemotron-3.5-super-vl-120b-a12b` in `NIM_DEFAULT_CHAIN`
   (`src/prophet_agent/nim/providers.py`, lines 22–28). The chain order also sets the judge, so it touches judging.
   - The owner's last answer was "run the bigger comparison". It did not approve a chain change.
   - The 550B still returns 404 on all seven key slots (probe at 29 December).
   - Probe again before asking: `PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models`.

## D. Gaps the owner has to decide (from the side-task handover, not yet actioned)

9. Mission and notebook payloads are about 40 MB and 15 MB. They need server-side pagination or trimming.
10. The production API runs default OpenMP settings. The gate was changed (`scripts/check.sh` sets `OMP_WAIT_POLICY=PASSIVE`,
    `OMP_NUM_THREADS=2`), but the production API was not. The same stall can happen under load.
11. `test_production_check_refuses_a_loopback_page` takes about 28 s alone and over 3 min under load. It needs a time budget.
12. The corpus has 1,102 kept missions that are not reviewed (`corpus check: 345 re-checked, 1102 kept but not reviewed`).
13. No hosted CI: there is no `.github` directory and no check runs on GitHub. The gate is local `scripts/check.sh`.
14. "Show figures as a table" and "Change sharing" are text controls by design. Confirm the owner still wants that.
15. Commits `84801d22` and `a8d0acb2` on `origin/main` still carry a `Co-authored-by: Grok Build` trailer. The owner chose
    to leave them. Record this in any PR or release notes. Do not force-push.

## E. Process gates still to audit (the agentic-architecture goal)

16. About 40 order-style sites remain. Each needs a fail-first test, then a change that keeps the fact check and drops the
    order. Known sites and the test that pins each one:
    - `src/prophet_agent/skills/analysis_cells.md:8` ("read the output before the next one"): style, keep or rephrase.
    - `src/prophet_agent/skills/outlier_shifts.md:8` ("Flag first, decide by cause"): method order, review against the
      skill's own rules before changing.
    - `src/prophet_agent/skills/missing_data.md:10` ("Put the series on a regular grid first"): data-correctness order, keep.
    - `src/prophet_agent/runtime/goal.py` (harness brief around line 1302, the five-failure brief): a loop note.
    - `goal.py` loop notes around lines 2148, 2571, 5120, 508, 5134.
    - Tool results: `research_tools.py`, `opendata_tools.py`, `sandbox_tool.py`, `source_table_tools.py`,
      `driver_scan_tool.py`, `league_backtest_tool.py`, `data_tools.py`.
    - Lane and sub-agent briefs: `lanes.py`, `agents.py`, `a2a.py`. Some are pinned by
      `tests/prophet_agent/test_subagent_durability.py:181` and `test_harness_delegation.py:132`.
    - Contract recipes: `contracts.py` lines 481, 557, 588, 749, 4826, 5206.
    - Scan `next_step`: `prophet_scan.py` lines 1243, 1288.
    Done so far: `data_sources.md` and `profile_data.md` (commit `417bb53e`, test `tests/prophet_agent/test_playbook_gates_are_advice.py`).
17. Before deleting an order, check which test pins the phrase: `rg -n "<phrase>" tests`.

## F. Open UI and API items

18. API.md wording and status codes still have gaps: the notebook turn body (`model`, `temporary`), mission create body
    (`model`, `temporary`, `denied_tools`), quick-answer bodies, 201 and 202 codes on creates, 404 and 503 on resume, continue
    and answer-now, the poll `after_step`, notebook list counts, the notebook `version` and `?since=`, `PATCH
    /api/missions/{id}` fields, the artifact `forecast` field, `GET /api/tools` fields, and conventions 500 and 502.
    Route coverage is done (`6e048454`). Wording is not.
19. Console UI: an unmarked live draft says "not yet checked"; a checklist counts line is not in the spec; the stop note is
    lost on reload (needs `cancel_requested` in the snapshot); the offline Retry control.
20. Browser verification: the panel picker (`ae5581e5`) and the home Approve toggle removal (`ec15a072`) have only offline
    tests. Run the API on a non-8010 port and check them in the browser. Use the console dev server only with
    `PROPHET_CONSOLE_DEV=1`.
21. Planner adoption of `magnitude_kind`: confirm on new missions that a current observed value is marked `level`.
22. Legacy answers: old China steel answer `data/quality_live/china_steel_c781690c_answer.md` (git-ignored) still shows
    level-as-size cells.

## G. Goal items not yet started (be honest about these)

23. Harder research missions: the goal asks for a few. Only the comparison ran this session. None of the macro or micro
    (economic, political, social) harder missions was run again on the current code.
24. TimesFM audit, UI/UX audit, data-analytics audit: none done this session beyond the items above.
25. ADR, DoD and TODO logs: only commit messages and the comparison note are written for this session. Make a decision log
    under `docs/prophet/` before claiming the TDD-with-logs requirement is met.
26. Reverse-engineering top products and the agentic-researcher best-practice pass: not done.

## H. Commands the next agent will need

- Full gate, run in the background (about 27 minutes: pytest 15 min, node, typecheck, corpus about 28 min):
  `scripts/check.sh > /tmp/check.log 2>&1` (use a managed background shell; plain background children are killed when a
  command ends).
- Trailer strip before every push: `git log -1 --format=%B` then, if needed,
  `MSG=$(git log -1 --format=%B | grep -v '^Co-authored-by:'); NEW=$(git commit-tree 'HEAD^{tree}' -p HEAD^ -m "$MSG"); git reset --soft "$NEW"`.
- Graph after code edits: `graphify update .`.
- Check a revision without a two-argument `rev-parse` (it fails on two refs): `git rev-parse --short origin/main`.

**Definition of done for this takeover:** batch results judged and in the note, the chain question answered by the owner,
and every item in sections D to G either done with evidence or explicitly handed to the owner. The goal stays active until
the full objective is verified against current repo state. Do not call it complete earlier.
