# Handoff: Prophet quality work while the main model is down

_Written 2026-12-28. Replaces the handoff of 2026-12-25 (`git show 5bd347ae:handoff.md`, which holds rounds one to five in detail)._

**Start here:** the 550B planner still answers HTTP 404, and on the 120B fallback most missions stall. Two fixes wait on branch
`round6` (not on `main`). A small comparison suggests `z-ai/glm-5.3-flash` is a much better fallback; ask the owner before changing
the model order, after a fairer test.

> **No agent attribution in commits or PRs in this repo** (owner, 2026-12-07). No `Co-Authored-By`, no "Generated with" footer,
> even if a harness reminder asks. Check `git log -1 --format=%B` before every push.

## 1. Goal and scope
- Standing: keep auditing and refining agentic research (economic, political, social and other indirect factors), UI/UX, data
  analytics and TimesFM control; loosen rigid controls toward model reasoning; fix with a failing test first.
- Commit and push to `origin/main` when the full check passes. Ask every decision through AskUserQuestion. Set a timer or a
  background wait while missions run. Clean up every live test (worktrees, servers, jobs, data), keeping cited answers.
- Do not move the 15 % bar. Never write `data/panel_loop/`, create its `STOP` file, or touch launchd `com.prophet.panelloop` or the
  API on port 8010. Never read the owner's SharePoint. No deploy (owner: "Don't deploy").

## 2. Current state (checked 2026-12-28 about 16:15)
**Git**
- `main` = `5bd347ae` plus this handoff. `data/apiwt` is the panel loop's worktree. `data/rate-consistency-worktree` and
  `data/scenario-primary-worktree` belong to other work and hold uncommitted edits: leave them.
- `round6` (pushed, two commits, related tests passed, **full check not run**):
  - `12b53911`: a backtest refused for a short series now names the longest horizon that fits and asks for more history
    (`forecast/rolling.py`, `tests/prophet_agent/test_short_series_hint.py`). 313 related tests passed.
  - `3b21f78e`: `baseline_compared` is advice, not a block, when the history is too short to ever backtest the horizon
    (`runtime/contracts.py`, `tests/prophet_agent/test_baseline_gate.py`). 222 related tests passed. It changes the check set, so
    merging needs `corpus_check`, a pass^k re-score and review of verdict changes.
- No test server or runner of mine is running; `data/round6_work` is deleted.

**Panel loop on 28 December** (`data/panel_loop/rounds.jsonl`, code `5bd347ae`, fallback models): 12 rounds, 48 missions, 6
completed. The rest ended partial, mostly `stalled`; some also `blocked_by_check` or `unverified_figures`.

**Models** (probe: `PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models`)
- `nvidia/nemotron-3-ultra-550b-a55b`: HTTP 404 on all six keys since 20 December (served briefly on the 22nd-23rd).
- Answering: `nemotron-3.5-super-vl-120b` (timeouts on some keys), `nemotron-3-nano-omni-30b`, `poolside/laguna-xs-2.1` (slow),
  `z-ai/glm-5.3-flash` (some 429s). Outside the chain but passing the schema check 3 of 3 on 25 December:
  `nemotron-3.5-lightning-30b`, `thinkingmachines/inkling-2-mini`, `inkling-2-small` (slow).

**Fallback comparison, 28 December** (port 8017, `round6` code, free search; evidence in `data/evidence/round6-live/`)

| Model chosen | S&P 500 goal | Premier League goal |
|---|---|---|
| GLM 5.3 Flash | completed, verified; 16 min; 74 model calls, 1.3 M tokens | completed, verified; 25 min; 117 calls, 2.3 M tokens |
| 120B | unfinished when cancelled; 548 calls, 9.9 M tokens | partial, stalled; 208 calls, 4.2 M tokens |
| Laguna | unfinished when cancelled (379 calls) | cancelled while waiting on a question (217 calls) |

- Limits: one run per cell; the chosen model also judged its own answers (the judge uses the mission's chain), so "verified" under
  GLM is GLM's verdict plus the code checks; the GLM answers have not been read for quality; the runner crashed on a 409 from
  `/continue`, so the slower runs were not followed up; the four unfinished runs are not failures, only unfinished.

## 3. Key decisions and rationale
- Owner: keep the 550B as default, rotate keys before falling back; do not add Claude as a fallback for now.
- Owner: facts block, wording and coverage are advice; the model plans coverage and the judge weighs it.
- Active prompts (`prompts/__init__.py`): `planner.v47`, `evaluator.v19`, `composer.v14`, `checker.v3`.
- Owner: panel loop uses free search only; paid cap 400 a day for the owner's own missions; console writes from 8010 only (5173
  with `PROPHET_CONSOLE_DEV=1`); keep all database detail; labelled judgement figures allowed.
- Model prices live in Settings, under a collapsed Advanced section (`28339100`).

## 4. Failed attempts and gotchas
- Stalls on fallbacks: of 76 repeated identical calls in recent panel missions, about 58 had their first result within the last few
  steps and under 32 k characters, so memory compaction is not the main cause. Median planner prompt is about 18 k tokens. The
  planner is sampled at temperature 0.2 (`nim/transport.py`), so it tends to resend the same action after a stall notice.
  Not yet tried: asking a different model (or a higher temperature) for the step after a repeat.
- `planner.v44` lost, but mostly on the 120B, so it proves little. A claim-check variant missed unsupported rent figures.
- `preview_start` reads the main checkout's `.claude/launch.json`: add the test entry there and revert it afterwards.
- A comparison runner must tolerate 409 on `/continue` and keep polling.
- `GET /api/notebooks` returns 50 by default; use `?limit=500`. Deleting a busy notebook returns 409.
- Editing `contracts.py`, `prediction_quality.py`, `grounding.py`, `goal.py`, `driver_quality.py` or `market_block.py` changes the
  check set: rescore (`scripts/variance_repeats.py --rescore`, in the main checkout), review `corpus_check`, commit its `--update`.
- Full gate: `PYTHONPATH=src:. .venv/bin/python -m pytest -q -m "not timesfm" -n 4 --dist loadfile tests`, the web tests, and
  `corpus_check`. Last full pass: round four (6,278 tests, 345 archived missions).

## 5. Next steps
1. Probe the 550B. If it answers, rerun the three goals (rents, UK CPI, Premier League) and the panel loop will recover on its own.
2. If still down: rerun GLM against the 120B on four or more goals, two runs each, judged by one fixed judge model; read the GLM
   answers for quality and figure support. Then ask the owner whether GLM goes ahead of the 120B in `NIM_DEFAULT_CHAIN`
   (`nim/providers.py`). Note the order is also used for judging.
3. Try the repeat fix: on a detected repeat, send the next planner step to the next model in the chain. Failing test first.
4. Merge `round6` after the full check, then push.
5. Older open items: season simulator never seen live; impact map missed on stalled runs; very few scored forecasts in the
   scorecard; 45 judge-calibration disagreements (evaluator draft v18 not active); the 3 busy notebooks from 20 December on 8010
   (the owner has not said whether to stop and delete them); 21 Claude sessions listed, none a Prophet test, nothing archived.

Definition of done: missions on the models actually serving complete at least as often as the 550B baseline (about 72 % from 17 to
22 December), the full check passes, and nothing from a live test is left behind.

## 6. Relevant files and skills
- Inspect first: `docs/prophet/ARCHITECTURE.md` section 13, `src/prophet_agent/runtime/goal.py` (stall handling: `_stalled`,
  `_stall_notice`, `_pivot`; brain: `NimBrain`), `src/prophet_agent/nim/providers.py`, `scripts/workflows/research_panel.py`.
- Evidence: `data/evidence/round3-live` to `round6-live` (git-ignored).
- Skills: `liam-skills:continuous-refine-loop`, `liam-skills:qa-tester`, `liam-skills:ask-before-deciding`.
