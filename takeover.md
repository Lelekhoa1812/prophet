# Takeover: next steps for Prophet, from 29 December 2026

_Written: 2026-12-29, about 23:30 (UTC+11). Read `handoff.md` for decisions and session rules. This file is the ordered work
list._

**Start here:** wait for comparison batch 2 to print `ALL DONE`, fill its gaps with one command, judge it, then ask the owner
about the model order. Do not change `NIM_DEFAULT_CHAIN` without that answer. The previous agent has stopped working.

## A. The running comparison

1. Processes (find them by port and name; PIDs can change):
   - Runner loop: batch 2, `compare.py ... runs_r2`. Log `data/evidence/cmp_20261229/cmp_r2.log`.
   - API on port 8018 (`lsof -nP -iTCP:8018 -sTCP:LISTEN`). It exists only for this comparison. **Do not restart it before the
     gaps are filled**: it still runs the code the other cells ran on.
2. State at about 23:30:
   - Batch 1 (`runs_r1`): six cells final. Two never ran (`SPX` and `AUUNEMP` on the 120B): HTTP 429, the running-mission
     limit, which the runner did not handle then.
   - Batch 2 (`runs_r2`): six cells logged, of which three hit the 75-minute poll cap while still `running` (`EPL` 120B and
     GLM, `AUUNEMP` 120B). One cell was still polling and one was lost to the same 429.
3. Fill the gaps, after batch 2 prints `ALL DONE`. The fixed runner skips final cells, collects unfinished ones from their
   original mission, and waits on 429. Run it in a managed background shell (plain background children die):
   ```bash
   cd /Users/liamle/Downloads/prophet
   for r in r1 r2; do PYTHONPATH=src .venv/bin/python data/evidence/cmp_20261229/compare.py \
     data/evidence/cmp_20261229/runs_$r z-ai/glm-5.3-flash,nvidia/nemotron-3.5-super-vl-120b-a12b SPX,EPL,GOLD,AUUNEMP \
     > data/evidence/cmp_20261229/fill_$r.log 2>&1; done
   ```
   Done when both fill logs end `ALL DONE` with no `Traceback`, and each folder holds 8 files with a final status.
4. Judge:
   ```bash
   PYTHONPATH=src .venv/bin/python data/evidence/cmp_20261229/judge.py data/evidence/cmp_20261229/judged_r1_r2.json \
     data/evidence/cmp_20261229/runs_r1 data/evidence/cmp_20261229/runs_r2
   ```
   The judge is one fixed model (nemotron nano-omni), blind to the writer. It also lists dates after 29 December that a sentence
   presents as measured. On a trial it gave 4 of 5 to an answer with such a date, so read the answers too.
5. Add a "Larger run" section to `docs/prophet/FALLBACK_COMPARISON_20261229.md` (status, stop reason, minutes, iterations,
   steps, characters, judge means, date findings, hand-read errors). State these limits: **minutes are inflated** (two full
   gates ran on the same machine between about 21:42 and 22:47), the two batches filled gaps at different times, and the judge
   is one small model. Commit and push.
6. Stop the 8018 server. Then `graphify update .` if code changed.
7. Ask the owner (AskQuestion) whether GLM 5.3 Flash goes ahead of the 120B in `NIM_DEFAULT_CHAIN`
   (`src/prophet_agent/nim/providers.py`, lines 22–28). The order also sets the judge. Probe the 550B first:
   `PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models` (HTTP 404 on 29 December).

**Do not touch:** port 8010, `data/panel_loop/`, launchd `com.prophet.panelloop`. The old 8017 test server was stopped.

## B. Known and not cleared (each needs an owner decision or more work)

8. **Payload size.** Mission and notebook payloads reach about 40 MB and 15 MB (reported by a side agent, not re-measured).
   Needs server-side paging or trimming: an API contract change, so ask first.
9. **Model arithmetic errors.** A 120B answer reported an MAE of 0.0267 index points on a series near 7,400. The model's own
   cell computed it. No harness fix was made. Consider it in the model choice.
10. **Commits `84801d22` and `a8d0acb2`** carry a `Co-authored-by: Grok Build` trailer. The owner chose to leave them.
11. **Old answers** keep what they printed (level-as-size cells, the future-dated close). New runs use the fixed code.
12. **Not verified in a browser:** panel series picker, removed home Approve toggle, live "Not yet checked" draft label, stop
    note after reload. Offline tests, typecheck and the gate cover them. Check on a non-8010 port (5173 console needs
    `PROPHET_CONSOLE_DEV=1`).
13. **Not verified live:** that planners mark observed values `magnitude_kind: level`, and that a new run with an unfinished
    month reports it as such.
14. No hosted CI (local `scripts/check.sh` only). About 1,106 kept corpus missions are unreviewed. Two old panel missions from
    20 December wait on a question.
15. Looked at and not changed: the loopback render refusal took 1.9 s here (reported slowness did not reproduce); offline
    mode already retries by itself (no manual Retry button); the checklist counts line is not in the chat states spec.

## C. Goal work still to do

16. About 40 order-style process sites (keep the fact check, drop the order; fail-first test each):
    `runtime/goal.py` (five-failure brief near 1302; loop notes near 508, 2148, 2571, 5120, 5134), tool results in
    `research_tools.py`, `opendata_tools.py`, `sandbox_tool.py`, `source_table_tools.py`, `driver_scan_tool.py`,
    `league_backtest_tool.py`, `data_tools.py`; briefs in `lanes.py`, `agents.py`, `a2a.py` (pinned by
    `test_subagent_durability.py:181`, `test_harness_delegation.py:132`); recipes in `contracts.py` (481, 557, 588, 749,
    4826, 5206); `next_step` in `prophet_scan.py` (1243, 1288). Line numbers predate today's commits: search before editing.
    Method orders that protect data correctness (for example `missing_data.md`) should stay.
17. Harder research missions (macro, micro, economic, political, social). None was run on the current code.
18. TimesFM control, UI/UX and data analytics audits. Not done this session.
19. ADR, DoD and TODO logs under `docs/prophet/`. Only commit messages and the comparison note exist.
20. Reverse-engineering top products and a best-practice research pass. Not done.

## D. Working notes

- Gate: `scripts/check.sh`, 19 to 35 minutes, in a managed background shell. It stops at the first failing step.
- Before every push: `git log -1 --format=%B`; strip `Co-authored-by` with
  `MSG=$(git log -1 --format=%B | grep -v '^Co-authored-by:'); NEW=$(git commit-tree 'HEAD^{tree}' -p HEAD^ -m "$MSG"); git reset --soft "$NEW"`.
- While missions run from this checkout, edit in a worktree (skills and sandbox libraries are read from disk).
- Editing `contracts.py`, `prediction_quality.py`, `grounding.py`, `goal.py`, `driver_quality.py` or `market_block.py` changes
  the corpus check set (see `handoff.md` section 4).

**Definition of done:** section A finished and the chain question answered; sections B and C done with evidence or explicitly
accepted by the owner. The goal is not complete.
