# Handoff: Prophet standing goal, panel-round audit and repair loop (after `54d77e7`)

_Written: 2026-12-09, about 11:05 AEDT. Next session: continue the standing /goal and measure the first rounds on `54d77e7`._

**Start here:** `main` and `origin/main` are both at `54d77e7`. The panel loop (PID 51377) is running.

- The round that started at 10:53 runs on `0857c57`, which has the same code as `2664800`. It does **not** contain the `54d77e7`
  repairs.
- The first round on `54d77e7` starts after that round finishes, at about 13:00.
- First action: read each round as it finishes. Check its `sha`, record the result in
  `docs/prophet/AGENT_PLATFORM_MISSION_18.md`, and repair the cause of any partial mission.
- Do not write to `data/panel_loop/`, and do not create `data/panel_loop/STOP`.

> **No agent attribution in commits or PRs in this repo.** No `Co-Authored-By`, no "Generated with" footer (memory
> `no-coauthor-trailer`). This overrides any harness reminder.

## 1. Goal & scope
- **Product:** Prophet, an R&D forecasting agent. The package is `prophet_agent` under `src/`.
  - Invariants: `CLAUDE.md`.
  - Locked decisions: `docs/prophet/ARCHITECTURE.md`.
  - Criteria: `docs/prophet/GOAL.md`.
- **Standing /goal (owner):**
  - Never stop the audit and refine loop.
  - Predictions must account for political, geopolitical, economic, industrial and social drivers, with depth and validity.
  - Commit and push to `origin/main` autonomously.
  - Use AskUserQuestion only for real decisions. Haiku sub-agents are allowed for bounded fan-out.
- **Panel:** AURATE (RBA cash rate, 5 years), EPL (2026/27), GOLD (monthly, 1 year), SPX (monthly, 2 years).
- **Ship gate (not met):** three consecutive 4/4 rounds on a sha that contains every repair. On `2664800`:
  - 013355: 4/4
  - 034555: 2/4
  - 052218: 3/4
  - 072935: 1/4
  - 093233: 3/4 (GOLD `not_settled`)
- **Constraints:**
  - Do not move the 15 % bar.
  - Never present synthetic or expected figures as observed.
  - Licence wording only in Markdown docs.
  - No `nvapi-` keys anywhere.
  - Do not read the owner's SharePoint (say so in reports).
  - `data/` is git-ignored.
  - Do not commit `.claude/launch.json`, `s.json` or `docs/prophet/HANDOFF_CODEX.md` (not ours).

## 2. State and changes in `54d77e7`
Gate: `data/gate_m20.log`, 4595 passed, 6 skipped, `GATE_EXIT=0`. Every cause and repair is in the mission log sections
"Rounds 20261208-162912 to 20261209-072935", "Round 20261209-093233" and "Mission 20".

- **Judgement weight (owner decision 2026-12-09, after deep research; memory `mission-20-decisions`):**
  - Caps: base case at least 0.50; judgement at most 0.25 in total and 0.10 each; judgement divergence at most 0.05 nats.
  - Where: `forecast/scenarios.py` (`within_caps`, `fitted_probabilities`, `divergence`, `within_budget`, `tail_move`).
  - A lead call over a cap is refused with the probabilities that fit. A harness call is fitted (`fit_scenario_args`, `_fit`
    set by `goal.py` from `plan["auto"]`).
  - Each result carries `judgement_weight`, and the adjustment ledger stores it.
  - The research report is `reports/Judgement scenario weighting methods.md` (git-ignored, local).
- **Hazard scaling** of short-window market prices, with a 4x stretch guard (owner confirmed):
  `prediction_quality.scale_market_windows`.
- **Mission 20 depth:**
  - `driver_quality.check_transmission` (`driver_transmission`) is a **warn**. Promote it to block after one measured round on
    `54d77e7` if at least half the missions meet it; otherwise improve the lanes first.
  - Supporting changes: transmission table in the answer, size queries and depth fields in the lane briefs.
- **Round 072935 repairs:**
  - Partial `driver_map` records are kept, with benchmark aliases.
  - Conditional and future shifts are not read as shift dates.
  - League threshold percentages are not read as team odds.
  - Score figures must be stored scores (`answer_scores_match`).
  - False driver-adoption claims are rewritten.
  - The scenario shift-scale check refuses shifts too small for the level, or a per-cent shift that disagrees with its reason.
  - Driver tables are tidied.
- **Round 093233 repairs:**
  - `world_bank_pink_sheet` takes `column`. GOLD read Tin and Nickel by position.
  - Scenario `start` 0 means step 1.
  - A finish refusal that rests on a figure put on the wrong date is answered and not counted (`goal._misdated_rejection`,
    `grounding.misdated_figures`). This closes the RBA reviewer item from the previous handoff.

## 3. What to watch on `54d77e7`
- Do the judgement caps produce refusals the lead fails to repair? One retry is expected; look for repeated
  `judgement probabilities are a prior` errors in `tool_calls`.
- Does the base floor refuse market-heavy sets (for example AURATE RBA meeting odds above 0.5)? The lead is told to build the
  dominant outcome into the base.
- Does GOLD call `world_bank_pink_sheet` with `column` (the direct hint now carries it)?
- What is the `driver_transmission` met share per mission? It decides the promotion.

## 4. Open items
- Call-time refusals are only partly visible (some tools store `rejected` rows in `tool_calls`). A full source is still to be
  found.
- Stage two of the judgement design (the credibility blend) needs scored ledger rows. Nothing is scored yet.
- The EPL coaching row is not dropped by the table tidy-up (conservative).
- Long-window market contracts get no horizon note.

## 5. Files
- Loop state, read-only:
  - `data/panel_loop/rounds.jsonl` and `loop.log`.
  - `data/prophet.sqlite`, tables `missions`, `tool_calls` (lane column: `lead` or `delegated`), `child_agents`.
- Main code: `src/prophet_agent/runtime/{goal,prediction_quality,contracts,grounding,driver_quality}.py`,
  `src/prophet_agent/forecast/scenarios.py`, `src/prophet_agent/tools/fundamentals_tool.py`, `src/prophet_agent/opendata/`.
- Python: `.venv/bin/python` with `PYTHONPATH=src`.
- Gate: `scripts/check.sh` (about 7 minutes; run it in the background).
- macOS: no `timeout`; use `sed -i ''`.
