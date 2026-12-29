# Handoff: Prophet quality work while the main model is down

_Written 2026-12-28. Replaces the handoff of 2026-12-25 (`git show 5bd347ae:handoff.md`, which holds rounds one to five in detail)._

**Start here:** the 550B planner still answers HTTP 404, and on the 120B fallback most missions stall. Working-tree fixes
loosen process gates, read the argument names live planners send, and print unsized driver routes in the code-written view.
A small comparison suggests `z-ai/glm-5.3-flash` is a much better fallback; ask the owner before changing the model order,
after a fairer test.

> **No agent attribution in commits or PRs in this repo** (owner, 2026-12-07). No `Co-Authored-By`, no "Generated with" footer,
> even if a harness reminder asks. Check `git log -1 --format=%B` before every push.

## 1. Goal and scope
- Standing: keep auditing and refining agentic research (economic, political, social and other indirect factors), UI/UX, data
  analytics and TimesFM control; loosen rigid controls toward model reasoning; fix with a failing test first.
- Commit and push to `origin/main` when the full check passes. Ask every decision through AskUserQuestion. Set a timer or a
  background wait while missions run. Clean up every live test (worktrees, servers, jobs, data), keeping cited answers.
- Do not move the 15 % bar. Never write `data/panel_loop/`, create its `STOP` file, or touch launchd `com.prophet.panelloop` or the
  API on port 8010. Never read the owner's SharePoint. No deploy (owner: "Don't deploy").

## 2. Current state (checked 2026-12-28 evening)
**Git**
- `main` was `5bd347ae`. The working tree holds the 2026-12-28 quality-loop edits listed in `docs/prophet/QUALITY_LOOP_20261228.md`.
  `data/apiwt` is the panel loop's worktree. `data/rate-consistency-worktree` and `data/scenario-primary-worktree` belong to other
  work and hold uncommitted edits: leave them.
- `round6` was merged into this working tree: short-series backtest names the longest fitting horizon, and `baseline_compared` is
  advice when the history cannot cover the horizon. A short dated history still gets the asked forecast, with a history note.

**Latest missions in `data/prophet.sqlite` (read-only, after the 28 December laptop refresh)**
- Panel loop on 8010 is running again on old code `5bd347ae`: GOLD `50865be4`, EPL `c0c10ac6`, AURATE `089bb63f`, SPX `d1e17cec`.
- AURATE `07799be4`: interrupted.
- Earlier quality missions: GOLD `f27de9ee` partial; AURATE `251c7e4e` completed; SPX `57eb17a1` partial; EPL `4d5fb741` partial.
- Working-tree alias and view-block fixes are not live on 8010. Panel-loop missions were left untouched.

**Panel loop on 28 December** (`data/panel_loop/rounds.jsonl`, code `5bd347ae`, fallback models): 12 rounds, 48 missions, 6
completed. The rest ended partial, mostly `stalled`; some also `blocked_by_check` or `unverified_figures`.

**Models** (probe: `PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models`)
- `nvidia/nemotron-3-ultra-550b-a55b`: HTTP 404 on all seven key slots on 2026-12-28.
- Answering: `nemotron-3.5-super-vl-120b`, `nemotron-3-nano-omni-30b`, `poolside/laguna-xs-2.1`, `z-ai/glm-5.3-flash`.

**Fallback comparison, 28 December** (port 8017, `round6` code, free search; evidence in `data/evidence/round6-live/`)

| Model chosen | S&P 500 goal | Premier League goal |
|---|---|---|
| GLM 5.3 Flash | completed, verified; 16 min; 74 model calls, 1.3 M tokens | completed, verified; 25 min; 117 calls, 2.3 M tokens |
| 120B | unfinished when cancelled; 548 calls, 9.9 M tokens | partial, stalled; 208 calls, 4.2 M tokens |
| Laguna | unfinished when cancelled (379 calls) | cancelled while waiting on a question (217 calls) |

- Limits: one run per cell; the chosen model also judged its own answers; the GLM answers have not been read for quality.

## 3. Key decisions and rationale
- Owner: keep the 550B as default, rotate keys before falling back; do not add Claude as a fallback for now.
- Owner: facts block, wording and coverage are advice; the model plans coverage and the judge weighs it.
- Active prompts (`prompts/__init__.py`): `planner.v53`, `evaluator.v20`, `composer.v15`, `compactor.v3`, `checker.v3`.
- Owner: panel loop uses free search only; paid cap 400 a day for the owner's own missions; console writes from 8010 only (5173
  with `PROPHET_CONSOLE_DEV=1`); keep all database detail; labelled judgement figures allowed.
- Model prices live in Settings, under a collapsed Advanced section (`28339100`).
- Fast-mode stays off.

## 4. Failed attempts and gotchas
- Stalls on fallbacks: of 76 repeated identical calls in recent panel missions, about 58 had their first result within the last few
  steps and under 32 k characters, so memory compaction is not the main cause. Median planner prompt is about 18 k tokens. The
  planner is sampled at temperature 0.2 (`nim/transport.py`), so it tends to resend the same action after a stall notice.
  After a repeated identical result, the next planner step starts at the next model in the chain. Chain order is unchanged.
- `planner.v44` lost, but mostly on the 120B, so it proves little. A claim-check variant missed unsupported rent figures.
- `preview_start` reads the main checkout's `.claude/launch.json`: add the test entry there and revert it afterwards.
- A comparison runner must tolerate 409 on `/continue` and keep polling.
- `GET /api/notebooks` returns 50 by default; use `?limit=500`. Deleting a busy notebook returns 409.
- Editing `contracts.py`, `prediction_quality.py`, `grounding.py`, `goal.py`, `driver_quality.py` or `market_block.py` changes the
  check set: rescore (`scripts/variance_repeats.py --rescore`, in the main checkout), review `corpus_check`, commit its `--update`.
- Full gate: `scripts/check.sh`. FreeRouter default-endpoint tests must ignore a local `.env` `FREEROUTE_BASE_URL`.
- Live missions must use a port other than 8010.

## 5. Next steps
1. Probe the 550B. If it answers, rerun the three goals (rents, UK CPI, Premier League) and the panel loop will recover on its own.
2. If still down: rerun GLM against the 120B on four or more goals, two runs each, judged by one fixed judge model; read the GLM
   answers for quality and figure support. Then ask the owner whether GLM goes ahead of the 120B in `NIM_DEFAULT_CHAIN`
   (`nim/providers.py`). Note the order is also used for judging.
3. Finish the full offline gate on this working tree, review `corpus_check`, then commit and push.
4. Live harder missions on a non-8010 port: macro and micro consequences, not only the easy panel goals. On 28 December evening, GPR `4f08ce3b` and EPL `84cdd371` finished partial on 8017. Neither recorded `driver_map`, so the view block was empty. The GPR answer copied the planner's evidence dump and a clip that ended mid-word; delivery now strips that dump and drops the incomplete sentence. Live `web_search` with several `queries` and `web_fetch` with `urls` were refused until the lookup wrapper read those names. Last-turn, pivot, and failure-streak notes now name the fact without ordering against a repeat. A researcher lane brief names `driver_map` as a record route without ordering a record before finish. Alias `driver_map` records now survive read-back. Forecast tools read `series` and `period`. The console chart shows the history note and provenance label, and a waiting quick forecast keeps Stop. UK energy transmission mission `24c477a6` finished partial on 8017: 7339 characters, measured starting points separated from judgement, political and social responses named, no `driver_map`, no view block. The lead asked the person for published CPI, Bank Rate, pay and retail figures. An approval question no longer offers Skip. The pack chart names the source and prints the history note. A retry after start 503 returns the first mission. Notebook turns now carry Approve actions, so `save_table` can pause. On 8018 the Approval card showed Approve and Reject, no Skip, and the table `totals` was kept after Approve. The lead listing now shows the full `driver_map` contract. Finish-refused, fact-check, stall and repeat notes name the gap and leave finish on offer. A Plan card no longer offers Skip. AU cash-rate mission `e86804d7` completed on 8017: 6177 characters, unemployment named as the only measured channel, political and social responses named, no `driver_map`, no view block. `save_table` now keeps the live inline `columns`/`table` call. `control_lab`, `calibrate_intervals` and `panel_backtest` read `series` and `period`. Remaining lookup, download, lane, sandbox and scan notes name the fact. The report cover now names the series source and does not claim nothing is synthetic. Notebook turns accept `plan_first`, and the notebook composer shows Plan first. China steel mission `c781690c` is still running on 8017 after the computer restart: steps 142, 231 and 266 recorded traced `driver_map` findings, and the code-written view block lists them, including political and social responses. Early records failed on `{record: [...]}` wrappers; `driver_map` now reads those lists, and kind `judgement` is read as researched. Cancel now closes a paused checkpoint or interrupted turn.
5. Older open items: season simulator never seen live; very few scored forecasts in the scorecard; 45 judge-calibration
   disagreements (evaluator draft v18 not active); the 3 busy notebooks from 20 December on 8010; 21 Claude sessions listed,
   none a Prophet test, nothing archived.

Definition of done: missions on the models actually serving complete at least as often as the 550B baseline (about 72 % from 17 to
22 December), the full check passes, and nothing from a live test is left behind.

## 6. Relevant files and skills
- Inspect first: `docs/prophet/ARCHITECTURE.md` section 13, `src/prophet_agent/runtime/goal.py` (stall handling: `_stalled`,
  `_stall_notice`, `_pivot`; brain: `NimBrain`), `src/prophet_agent/nim/providers.py`, `scripts/workflows/research_panel.py`.
- Evidence: `data/evidence/round3-live` to `round6-live` (git-ignored). Quality loop: `docs/prophet/QUALITY_LOOP_20261228.md`.
- Skills: `liam-skills:continuous-refine-loop`, `liam-skills:qa-tester`, `liam-skills:ask-before-deciding`.
