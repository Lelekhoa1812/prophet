# Prophet: handoff for the next coding agent (Codex)

Written 2026-12-05, after commit `22d97b8` on `main` (pushed to `origin/main`). Read this file first, then the files
it names. It is a map and a state record, not a substitute for them. Where a figure comes from a live run or a
measurement, the source is named. Where I did not verify something in this pass, the text says so.

## 0. The short version

- **What Prophet is.** A domain-independent R&D forecasting agent. A durable goal loop plans, calls tools (including
  TimesFM 3), asks structured questions, runs sandboxed analytics and produces charts and documents. It is read-only
  against any ERP and is not connected to production. Package `src/prophet_agent/`.
- **The goal being run.** The *Mission 12 panel*: four open research missions, run every round by a loop, judged
  against a strict ship gate (section 6). Current streak toward the gate: **0 consecutive 4/4 rounds**.
- **Where it is now.** Batch 97 (a tool that a sub-agent lane re-sends after its pivot is withdrawn for that lane) is
  on `main` at `391e594`. Two panel rounds have run on it: repeat stops fell from 15 per round to 6 and 13; met
  lanes went from 1 of 21 to 4 of 40 across the two rounds. The rounds were 2/4 and 3/4. Both are small counts.
- **What is running.** A panel loop (`scripts/workflows/panel_loop.py`, PID was 43399 at 12:23) that repeats the
  panel until `data/panel_loop/STOP` exists. A round started at 13:26 on `dd5f228`. Check it with `pgrep -fl
  panel_loop` before assuming it is alive.
- **Standing rules.** Commit and push to `origin/main` without asking (owner approval, ARCHITECTURE.md §6.5). Never
  commit `.claude/launch.json` or `s.json`. Licence wording lives only in Markdown documents. Never print, log or
  commit any `nvapi-` key.

## 1. Repository and environment

| Item | Value |
|---|---|
| Repo root | `/Users/liamle/Downloads/prophet` |
| Branch | `main`, tracking `origin/main` |
| HEAD at handoff | `22d97b8` (the GOAL audit of round 125718) |
| Python | `.venv/bin/python` (Python 3.12, created with `uv venv --python 3.12 .venv`) |
| Package path | run everything with `PYTHONPATH=src` |
| Test gate | `scripts/check.sh` (pytest, `-m "not timesfm"`); `scripts/check.sh --real` adds TimesFM tests (Apple silicon, cached weights) |
| Last gate result | 4202 passed, 6 skipped, exit 0 (batch 97, 367.8 s). Batch 96 was 4201 passed, 6 skipped, 430.7 s |
| Local API | port `8010` (`PROPHET_API_PORT`), served by the loop from the git worktree `data/apiwt` at HEAD |
| Working data | `data/` (git-ignored). `PROPHET_HOME` points the API's data at the repo root |

**Known environment traps.**
- A `uv pip install` run with a shell that has a different `VIRTUAL_ENV` installs into the wrong project. Always
  `uv pip install --python .venv/bin/python`.
- `timeout` is not on macOS. Use a bounded loop with `sleep`, or a monitor.
- `grep` here is ugrep and rejects long `.{0,N}` patterns. Do context extraction in Python.
- The zsh shell expands `grep --include=*.py` oddly. Use `find` or Python.

**Foreign files: do not commit.**
- `.claude/launch.json` is modified, with a diff this project did not make.
- `s.json` is untracked.
- `NIM.md` is tracked on purpose (owner decision). `.env` is git-ignored and was never committed. It is mode 644;
  whether to tighten it to 600 is an open owner decision (ARCHITECTURE.md §6.4).

## 2. Read in this order

1. `CLAUDE.md` (repo root): commands, architecture map, invariants. The invariants are binding.
2. `docs/prophet/ARCHITECTURE.md`: locked decisions, sections 1 to 12. §6 holds the owner decisions with status.
3. `docs/prophet/GOAL.md`: the mission, the completion criteria G1 to G20 (the table near the top), and the evidence
   log. It is long (about 4,556 lines). The newest batches and audits are at the bottom. Read the criteria table and the
   last 300 lines first.
4. `docs/prophet/SUBAGENT_LIFECYCLE.md`: what a shipped agent (Claude Code 2.1.304) does, labelled observed, inferred
   or unknown, and the ranked build list for sub-agents.
5. `docs/prophet/ANALYST_PLAYBOOK.md` and `src/prophet_agent/skills/` (18 playbooks read on demand by the
   `analyst_skill` tool).
6. `docs/prophet/LOCAL_INFERENCE.md`, `docs/prophet/DATASETS.md`, `docs/prophet/DATASET_LICENCES.md` for local models and
   data sources.

**Not read in this pass.** I did not re-read the full `GOAL.md` (missions 1 to 11 and their batches) or the
research reports under `reports/` and `research_notes/` (both git-ignored). The fundamentals-gap report
("Fundamentals models for six panel targets") is referenced in the goal text but I did not confirm its path. Verify
before relying on it.

## 3. Locked decisions (summary; the authority is ARCHITECTURE.md)

These are decided. Do not re-open them without the owner.

1. **Own durable runtime on SQLite WAL.** Append-only event log, step ledger, tool-call ledger with idempotency keys,
   single-writer lease, cooperative cancel and pause. No framework for the core. (§1)
2. **Replay reads the ledger, never asks the model again for a completed step.** Steps are at-least-once; every
   side-effecting call carries an idempotency key and records its result before the step is marked done. A call left
   "started" by a crash is not retried; the mission stops with `outcome_unknown`. (§1, CLAUDE.md invariants)
3. **Prompt layout is fixed** (system and tool schemas first, then brief, then state pointers, then transcript, then
   volatile data). The primary model is fixed per mission. (§2)
4. **NIM transport follows NIM.md §4.2 with fixes F1 to F6** (wall-clock budget per request; non-blocking key
   acquisition; Retry-After capped at 120 s; 401/403 retires a key for 10 min; model demotion rules; 413 moves to the
   next model without demotion; usage kept). (§3)
5. **Package name `prophet_agent` is kept.** A rename is open, owner's call. (§4, §6.2)
6. **TimesFM 3 is R&D only.** Weights are under the TimesFM Non-Commercial Licence v1.0. No commercial decisions,
   client deliverables or paid services. Any client use needs written sign-off from Bill or Ly, or a switch to TimesFM
   2.5 (Apache-2.0) or the statistical baselines. (§5, CLAUDE.md)
7. **Licence and research-use wording lives only in Markdown documents** (README.md, NOTICE.md, CLAUDE.md, docs/). Never
   in UI, prompts, skills, contracts, API responses, tools or code strings. Enforced by
   `tests/prophet_agent/test_licence_wording_guard.py`. Locked 2026-11-22. (GOAL.md top, §5)
8. **Legacy `src/lab` and the `timesfm-erp` package were deleted** (commit 9cf4c01, owner instruction 2026-11-20). (§6.1)
9. **Final answers are composed in free text, not schema-bound.** Schema-bound decoding dropped newlines in strings
   (measured: 0 line breaks against 11). The evaluator decides whether the goal is met; the composer writes the
   Markdown from the evidence. (§8)
10. **Every figure in an answer is checked against tool evidence** (`runtime/grounding.py`). One repair pass, then a
    partial answer that lists what could not be verified. A marked approximation ("about", "~") within 1% of a printed
    figure is accepted. A figure no tool printed is refused. (§8, §9.8)
11. **"Done" is a check on the evidence** (`runtime/contracts.py`): data inspected before the forecast that stands,
    forecast compared with baselines, forecast health repaired, deliverables present, a four-stage analyst ledger.
    A blocking failure returns to the planner at most twice, then the answer is `partial_unverified`. (§9.3)
12. **Sub-agents are typed, briefed, scoped and isolated** (`runtime/agents.py`): types `general`, `researcher`,
    `analyst`, `modeler`, `verifier`, each with a tool allowlist and step budget. Depth 1 (a child cannot delegate).
    Up to 4 in parallel, 24 per mission. A child starts with a fresh history. (§11.1)
13. **Hand-back is a report with evidence.** A figure in a child's report that is not in its own tool results is
    flagged `unverified` by code, never by the model's word. (§11.2)
14. **Intervals are calibrated, never narrowed.** Split-conformal scaling of the 10-90 band, applied only when it is
    clearly closer to 80%. The point forecast is never changed. (§11.6)
15. **The harness delegates, not only the model** (`goal._harness_plan`). Market or macro goals get a researcher after
    the data is inspected; a long panel gets parallel analysts; five identical failures hand the cell to a fresh-context
    analyst. (§12.1)
16. **Not adopted:** nested delegation; a shared mutable workspace between children; a model-written verdict on a
    child's figures. (§11, §10.5)
17. **The 15 % improvement bar over the best baseline is not met** on the synthetic twin (measured +6.9 %, GOAL.md
    G13). **Do not move the bar to claim a win** (CLAUDE.md invariant).
18. **Synthetic or expected numbers are never presented as observed.** Every figure is labelled synthetic replay, real
    staging or measured.
19. **Owner decision, 2026-12-03:** the two unemployment missions (`VNUNEMP`, `AUUNEMP`) are not run in default rounds.
    They stay in the panel definition so explicit runs still work and their history is kept.
20. **Owner standing instruction:** keep committing and pushing to `origin/main` without asking for a YES. Keep the
    Investigate, Design, Implement, Execute, Test, Evaluate, Audit, Repair, Refine, Revalidate cycle.

## 4. Build strategy used so far (and the approach to keep)

The working method has been: run a real round, read the stored records for the failure, write a failing test that
reproduces it, change the code, gate, commit with the evidence, push, log the audit in `GOAL.md`, measure in the next
round. Keep it.

- **Reproduce from the record, not the summary.** Each mission keeps `mission.json` (full state) and `record.json` (the
  scored summary). Count from those.
- **Test first.** Each repair has a test that fails on the old code and passes on the new (for example
  `test_a_tool_a_lane_re_sends_is_withdrawn_at_the_pivot`). Repair tests for specific rounds sit in
  `tests/prophet_agent/test_r*_repairs.py`.
- **Gate before commit.** `scripts/check.sh` must pass with no new failures. A background gate run is not done until its
  log shows `GATE_EXIT=0` and the pass count. Do not read the wrapper's exit as success.
- **Audit every round into `GOAL.md`.** Each audit records the commit, the four results, lanes, met lanes, repeat stops,
  pivots, unverified figures, and the reading. Earlier audits are the template.
- **Measure before the next change.** Batch 97's effect is still two rounds of small counts. Do not stack another
  sub-agent change on it before the third round.

**Batch history for the sub-agent problem (for context):**
- Batch 94: quote-aware claim splitting; repeat note names `read_observation`; profile shows `last_values`.
- Batch 95: the sub-agent pivot note names `read_observation` and the step.
- Batch 96 (`d4ff8cd`): a sub-agent's first refused repeat is the stall; it pivots at once. Repeat stops were unchanged
  at 15; each lane still repeated after its pivot.
- Batch 97 (`391e594`): a tool re-sent after a pivot is withdrawn for that lane. `notes`, `board` and
  `read_observation` are exempt (`WITHDRAW_EXEMPT`). Withdrawal is recorded in the lane's history so a resumed run
  makes the same decision.

## 5. Files that matter, by area

### Runtime and goal loop
- `src/prophet_agent/runtime/goal.py` (about 4,720 lines): the plan, act, evaluate loop with stall detection and
  budgets. Key names and approximate lines: `_one_agent` (~2996), `_brief` (~2929), `_run` (~3640), `_repeat_of` (700),
  `_repeat_obs` (726), `_stalled` (~2788), `_pivot` (~2849), `partial_report` (~2874), `SUB_PIVOT_NOTE`,
  `MAX_SUB_PIVOTS = 2`, the default `stall_window = 3` (~243), `WITHDRAW_EXEMPT`. Line numbers drift; search by name.
- `src/prophet_agent/runtime/agents.py` (183 lines): sub-agent types, allowlists, step budgets.
- `src/prophet_agent/runtime/lanes.py` (323 lines): lanes share a board and identical web calls.
- `src/prophet_agent/runtime/contracts.py`: the finish gate and the derived checklist (`contracts.progress`).
- `src/prophet_agent/runtime/grounding.py`: figure checks; quote-aware claim splitting (`_claim_units`,
  `claimed_totals`).
- `src/prophet_agent/runtime/store.py`, `runner.py`: SQLite WAL store and the deterministic replayer that pauses on
  questions.
- `src/prophet_agent/runtime/prediction_quality.py`, `track_record.py`, `league_table.py`, `market_block.py`,
  `monthly_path.py`, `scan_table.py`: scoring and table helpers. Read each docstring before changing it.

### Forecasting
- `src/prophet_agent/forecast/`: `timesfm.py` (TimesFM 3 engine, MLX), `baselines.py`, `backtest.py`, `calibrate.py`
  (conformal intervals), `lab.py` (`control_lab`, paired treatment tests), `tsb.py`, `sports.py`, `season.py`,
  `availability.py`, `fundamental_models.py`, `scenarios.py`, `regimes.py`, `reconcile.py`, `global_gbm.py`.
- `availability.py` (read 2026-12-05): the Fantasy Premier League bootstrap file gives each player's status and chance
  of playing. A club's loss share becomes a log-goal shift of `-0.3 x share`, capped at 0.08, lasting 28 days.
  **ELASTICITY, CAP and HORIZON are assumptions, not fitted** (the module says so). No status history was available to
  fit them, so the effect is small by construction.

### Tools the loop calls
- `src/prophet_agent/tools/`: one module per capability, for example `panel_tool.py`, `sports_tool.py`,
  `fundamentals_tool.py`, `research_tools.py`, `opendata_tools.py`, `recession_probability_tool.py`,
  `prediction_markets_tool.py`, `risk_regime_tool.py`, `official_outlook_tool.py`, `skill_tool.py`, `lab_tool.py`,
  `calibrate_tool.py`, `sandbox_tool.py`, `timesfm_tool.py`. Each declares whether it is idempotent.

### Research (web, self-hosted)
- `src/prophet_agent/research/`: `search.py` (ddgs with a backend cascade), `fetch.py` (SSRF and robots guard,
  trafilatura then bs4), `rank.py`, `passages.py`, `primary.py` (primary-source registry), `queryplan.py`,
  `netguard.py`, `chart_vision.py`.
- **Open defect:** `research/fetch.py` (around lines 454 and 469) refuses PDFs, while `opendata/pdf_landing.py` can read
  them. Route PDFs through the reader.

### Open data
- `src/prophet_agent/opendata/`: `fetch.py`, `sources.py`, `catalogue.py`, `vn_labour.py`, `risk_indices.py`,
  `sp500_long.py`, `market.py`, `cftc.py`, `official_outlook.py`, `pdf_landing.py`, `store.py`. Keyless public data
  only: FRED, RBA tables, ABS, Vietnam statistics, World Bank, football-data.co.uk, Club Elo, the Caldara-Iacoviello
  and Baker-Bloom-Davis indices.

### NIM and local models
- `src/prophet_agent/nim/`: `transport.py` (NIM.md §4.2), `providers.py` (provider catalogue; `max_tokens_cap`, the
  local planner reply cap of 8,192), `probe.py` (live checks), `model_checks.py`, `schema.py` (schema expansion,
  `schema_expand` for NIM and Matilda), `errors.py`.
- `src/prophet_agent/local_llm/`: `ollama.py`, `vllm.py`, `llmfit.py` (hardware and model fit), `device.py`,
  `installers.py`, `jobs.py`, `registry.py`, `paths.py`.

### Sandbox (analytics Python)
- `src/prophet_agent/sandbox/`: `runner.py` (subprocess with `-I`, scrubbed environment, rlimits, a write-blocking audit
  hook, timeouts, sha256 manifest). Labelled a guardrail, not isolation. The memory cap is not enforced on macOS.
- `prophet_lib.py` (`pl`), `prophet_stats.py` (`ps`), `prophet_scan.py`, `prophet_events.py`, `prophet_pair.py`.
  `ps` is causal by default.

### API and UI
- `src/prophet_agent/api/`: FastAPI service (`app.py`, `service.py`, `panels.py`, `titles.py`, `outcome.py`,
  `sharing.py`, `bundle.py`). The service runs the orphan sweep thread; its `ProgrammingError` lines in test output
  are most likely a closed store at teardown (not changed).
- The web UI is separate. Verify its state before touching it.

### Scripts
- `scripts/check.sh`: the gate.
- `scripts/workflows/research_panel.py`: runs the panel missions (one notebook each).
- `scripts/workflows/panel_loop.py`: repeats the panel round after round.
- `scripts/workflows/prophet_workflows.py`: shared HTTP helpers (`call`, `CHECKPOINT_STATUSES`, `POLL_SECONDS`).
- `scripts/workflows/round_models.py`: per-round model selection.
- `scripts/backtest_twin.py`: the synthetic-twin backtest (G13).
- `scripts/fetch_datasets.py`: downloads the bundled datasets.
- `scripts/search_panel.py`, `scripts/eval_closed_form.py`, `scripts/score_track_record.py`,
  `scripts/clear-cache.sh`, `scripts/weather_open_data_check.py`, `scripts/build_eval_fixture.py`.

### Tests
- `tests/prophet_agent/`: `test_nim_transport.py` (75 tests), `test_subagents.py`, `test_subagent_durability.py`
  (batches 96 and 97), `test_contracts.py` (87), `test_r140733_repairs.py`, `test_r215931_repairs.py`,
  `test_licence_wording_guard.py`, `test_prediction_quality.py`, `test_runtime_durability.py`, `sandbox/test_sandbox.py`,
  `sandbox/test_prophet_stats.py` (88), `forecast/test_lab.py` (48), `forecast/test_calibrate.py` (17),
  `research/` (238), `tools/test_skill_tool.py` (19).

### Docs
- `docs/prophet/ARCHITECTURE.md` (decisions), `GOAL.md` (mission and evidence), `SUBAGENT_LIFECYCLE.md`,
  `ANALYST_PLAYBOOK.md`, `EVALS.md`, `LOCAL_INFERENCE.md`, `DATASETS.md`, `DATASET_LICENCES.md`, `AUDIT_2026-11-22.md`,
  `goal_mode_rea.md`, `subagents_architecture.md`, `agent_platforms_rea.md`, `durable_runtimes_research.md`,
  `fork_rewind_copy.md`, `mentions_rea.md`, `WEATHER_OPEN_DATA_RUN.md`, `EXPERIMENT_timesfm_joint_decoding.md`,
  `PLAN_*` files, `audit_round3/`, `investigation/`. This file: `HANDOFF_CODEX.md`.

## 6. The goal, the ship gate and current state

### 6.1 The panel
Six topics were the owner's set (2026-11-27), defined in `research_panel.py` as `PANEL`:

| Key | Domain | Goal (short) | In default rounds |
|---|---|---|---|
| `AURATE` | economics | RBA cash rate target, forecast 5 years with a range | yes |
| `EPL` | sport | 2026/27 English Premier League: contenders' points path | yes |
| `GOLD` | finance | gold price in USD/oz, monthly, 12 months | yes |
| `SPX` | finance | S&P 500, monthly, 24 months | yes |
| `VNUNEMP` | economics | Vietnam monthly unemployment, 2 years | no (owner, 2026-12-03) |
| `AUUNEMP` | economics | Australia monthly unemployment (SA), 2 years | no (owner, 2026-12-03) |

Each mission runs in its own notebook with web research on, no upload, one turn. Unattended answers follow `_pick`
(recommended option, else the first that keeps working, avoiding "upload", "synthetic", "approximate", "skip the
driver" and similar shortcuts). Unanswerable questions get the free-text `UNATTENDED_REPLY`.

### 6.2 The strict ship gate (owner's criteria, as recorded in GOAL.md batch 92)
All must hold:
1. Three consecutive live rounds at 4/4 `done_verified` on the active panel.
2. At least four fundamentals families quantified.
3. Scenario probabilities from a model or market where one exists.
4. Zero unverified figures.
5. Forecast bands covering 70 to 90 % on backtest.

**Open owner decision:** whether the gate should count sub-agent lane briefs met. Today it counts only the lead's
verdict, so rounds can be `done_verified` with zero met lanes. Changing the criterion waits for the owner.

### 6.3 Round history that matters
| Round (folder) | Commit | AURATE | EPL | GOLD | SPX | Notes |
|---|---|---|---|---|---|---|
| 20261205-094427 | d4ff8cd | done | done | done | done | 4/4, lanes 1 of 21 met, repeat stops 15 |
| 20261205-113808 | 8229902 | done | done | partial | done | 3/4, GOLD blocked_by_check |
| 20261205-121548 | 8229902 | partial | partial | done | done | 2/4 (before batch 97) |
| 20261205-123720 | 391e594 | partial (stalled, 0 lanes) | done | done | partial (blocked_by_check) | 2/4; repeat stops 6; met 2 of 16 |
| 20261205-125718 | 391e594 | done | done | done | partial (not_settled) | 3/4; repeat stops 13; met 2 of 24 |
| (running, started 13:26) | dd5f228 | | | | | check `summary.json` when done |

**Streak toward three consecutive 4/4:** 0 since 113808.

### 6.4 Metrics to read from each round
Per mission, in `data/research_panel/<round>/<KEY>/record.json`: `stop_reason`, `reason_codes`, `unverified_figures`,
`minutes`, and `subagent_health` with `subagents`, `met`, `repeat_stop`, `out_of_steps`, `no_report`, `pivots`. The
audit has used these throughout. Command used to read them (run from the repo root):

```bash
R=20261205-125718   # the round folder
for k in AURATE EPL GOLD SPX; do python3 -c "
import json
r=json.load(open('data/research_panel/$R/$k/record.json'))
h=r.get('subagent_health') or {}
print('$k', r.get('stop_reason'), r.get('reason_codes'), len(r.get('unverified_figures') or []),
      'lanes', h.get('subagents'), 'met', h.get('met'), 'repeat_stop', h.get('repeat_stop'), 'pivots', h.get('pivots'))
"; done
```

The round-level log is `data/panel_loop/loop.log` (one line per round: the folder, its start commit, and each
mission's stop). `data/panel_loop/rounds.jsonl` keeps a JSON line per round.

### 6.5 Metrics that define progress on sub-agents
- Repeat stops per round: baseline **15**; now **6** and **13** on batch 97.
- Met lanes: baseline **1 of 21**; now **4 of 40** across two rounds.
- Lanes with no report, lanes that ran out of steps: recorded, not yet driven down.

## 7. How to run things

Run every command from the repo root with the venv and `PYTHONPATH=src`.

```bash
# Offline gate (about 6 to 7 minutes; run in the background and read the log for GATE_EXIT and the pass count)
scripts/check.sh

# Live NIM checks (print status only; never keys)
PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe keys
PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models
PYTHONPATH=src .venv/bin/python -m prophet_agent.nim.probe models --thinking

# One research round over the four default topics, parallel
PYTHONPATH=src .venv/bin/python scripts/workflows/research_panel.py --parallel 2
# Named topics only
PYTHONPATH=src .venv/bin/python scripts/workflows/research_panel.py AURATE EPL

# The loop: rounds until a STOP file appears (spends NIM keys; the owner's standing instruction)
PYTHONPATH=src .venv/bin/python scripts/workflows/panel_loop.py
touch data/panel_loop/STOP          # stop after the current round

# Synthetic-twin backtest (G13), output to data/backtests/ (git-ignored)
PYTHONPATH=src .venv/bin/python scripts/backtest_twin.py
```

**Check whether the loop is alive:** `pgrep -fl scripts/workflows/panel_loop.py`. Read the tail of
`data/panel_loop/loop.log`. If the loop is down, do not start a second one. The loop waits while another round runs
(`panel_running()`) and restarts the API only when HEAD moves.

**Commit and push, in the established way:**
```bash
git add <the files of this change only>
git commit -m "Batch N: ...

Co-Authored-By: Claude Haiku 5.5 <noreply@anthropic.com>"
git push origin main
```
Do not `git add -A`. The foreign files above would be swept in.

## 8. Live evidence summary (for context, not for re-use as evidence)

- **Mission 12 (panel, sub-agents and availability).** Rounds 20261204 to 20261205 are the reference for the current
  panel. The availability change (FPL player statuses for EPL) went in at batch 91, and three consecutive 4/4 rounds
  happened on that code (batch 92), but the streak was lost later.
- **Mission 13 (local models).** Ollama and vLLM on an Apple M5 Pro, 48 GB, with Qwen3-30B-A3B.
  - Ollama run 5: error rate about 21 %, against 57 to 62 % in earlier Ollama runs. Ended `partial`. Defects D5 (the
    planner asks the user to confirm facts a tool measured), D6 (sandbox `NameError: ps` in the analysis stages), D7
    (central path 4.85 % repeated with no supporting result).
  - vLLM run 4 (`717a03e`): stalled. The local planner invented source names.
  - vLLM run 5 (`Qwen3-30B-A3B-Instruct-2507`, 64K): **still running at the last reading (10:20 on 2026-12-05)**.
    94 steps and 13 tool calls. The bottleneck is the planner's reply length (8,192 tokens at 10 to 12 tok/s, so one
    reply can take 10 to 14 minutes). The fix options (a lower planner reply cap or a shorter planner brief for local
    models) are **pending the owner's decision**.
  - Open: M13-6, the Ollama 40,960-token slot against the 64K asked for.
- **Mission 14 (NIM main model, `nemotron-3-ultra-550b-a55b`).** 12,054 attempts in one day: 34.5 % answered, 53.4 %
  HTTP 429 (rotated or waited out), 12 % schema refusals, mostly a missing `args`. The fix was `schema_expand` for NIM.
  Not re-measured over a full round.
- **Matilda notebook (Mission 14).** Repaired the same missing-`args` refusal with `schema_expand`.

## 9. Open items, ranked for the next agent

1. **Diagnose AURATE stalled with 0 lanes (round 123720).** A failure that needs a stored-step read. Not explained.
2. **Decide the gate change: count lane briefs met.** Owner's decision. Put the lane met share in `record.json` either
   way (SUBAGENT_LIFECYCLE build item 3).
3. **Sibling-scope line in lane briefs.** `_brief` does not say what sibling lanes cover. The next step from
   SUBAGENT_LIFECYCLE (item 2): add "another lane covers" from the sibling tasks, with a unit test and a round showing
   no duplicated lane task.
4. **Planner repeats a figure the evaluator flagged.** AURATE on round 232717: `4.35 %` was flagged at `eval:d0:35` to
   `d0:38` and written about fifteen more times. The FIRMMCRT monthly series ends at 4.83 % on 2026-11-30 and the RBA
   decision table shows 4.85 % from 4 November. Reconcile the two before any "current level" is written.
5. **Lanes that end without a written report, and lanes that stop for repeating a step.** Still counted, not reduced.
6. **PDF routing.** `research/fetch.py` refuses PDFs; `opendata/pdf_landing.py` reads them. Make the research path use
   the reader.
7. **EPL "market-weight 0.5" claim.** Unverified; recheck against the source.
8. **Mission 13 defects D5, D6, D7** (section 8). D6 (`ps` NameError) may already be fixed; check the test suite and a
   re-run before assuming.
9. **M13-6: Ollama context.** Cap the window at the model's trained length (40,960) or add the rope extension vLLM uses.
10. **Local planner reply cap.** Owner decision pending (section 8).
11. **Fundamentals depth.** The owner's standing request asks for political, geopolitical, economic, industrial and social
    drivers with a higher bar on validity. Measured evidence required: GPR and EPU indices (exact URLs and formats),
    RBA reaction functions, Okun's law for Australia and Vietnam, gold real-yield and dollar models, CAPE and the equity
    risk premium, Club Elo against bookmaker odds and Dixon-Coles. The research pass has not been re-run. If it is, use
    the `/deep-research` skill with Haiku sub-agents.
12. **Old notebooks and sessions cleanup.** The owner asked for it. The loop cleans the previous round's notebooks and
    folder, but the older clean-up has not been run.
13. **NIM and local-model tests** (owner request). NIM is covered through the panel. Local models are covered through
    Mission 13 runs, not through a finished run with a verified answer.
14. **Owner confirmations.** TimesFM licence in writing (Bill or Ly) before any client use; `.env` mode 600 or not;
    package rename or not.

## 10. Things that will go wrong, and what they look like

- **A round says `done_verified` but no lane met.** That is the gate's blind spot (section 6.2), not success. Read
  `subagent_health.met`.
- **`partial_unverified` on a figure no tool printed.** The grounding check is working. Find the figure in the
  transcript and decide whether the planner should print it (`pl.result`), not whether to relax the check.
- **A mission "stalled".** Read the lane records first (`repeat_stop`, `pivots`, `no_report`) and the state card, not
  the final text.
- **A push during a running round.** The loop restarts the API only before the next round, so a push does not break a
  round in progress. A notebook mission outside a round is interrupted by an API restart. Avoid pushing during a manual
  mission.
- **A gate run that looks finished.** The wrapper exits before the test output does in some background runs. Wait for
  `GATE_EXIT=0` and the pass count in the log.
- **Permission-classifier denials in an auto-mode session.** Read-only commands can still be run with the Read tool.

## 11. State at handoff (2026-12-05, about 13:50 AEDT)

- `main` at `22d97b8` on `origin/main`. Working tree: `.claude/launch.json` modified (foreign), `s.json` untracked
  (foreign), and this file `docs/prophet/HANDOFF_CODEX.md`, **new and uncommitted**.
- Panel loop: running (PID 43399 at 12:23). A round started at 13:26 on `dd5f228`, not yet finished when this was
  written. Its result is the next data point on batch 97.
- An autonomous check was scheduled for about 13:58 in the session that wrote this file. It is a wake-up, not a
  process. A new session does not inherit it.
- No commits were made for this handoff. Commit this file yourself if you want it in the repo:
  `git add docs/prophet/HANDOFF_CODEX.md && git commit` (with the attribution line), then push.
