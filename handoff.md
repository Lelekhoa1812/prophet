# Handoff: Prophet standing goal — panel-round audit and repair loop (after round 20261209-072935)

_Written: 2026-12-09 (about 10:10 AEDT). Focus for next session: general continuation of the standing /goal (keep the audit → repair loop going on the live panel)._

**Start here:** `main` and `origin/main` are both at `2664800` and in sync. The panel loop (PID 51377) is running. Round `20261209-093233` started on `2664800` at 09:32 and was still running at 10:06. The last finished round, `20261209-072935` (also on `2664800`), had AURATE `done_verified` and EPL, GOLD and SPX `partial_unverified`, with `blocked_by_check` on three missions. First action: diagnose the two partial missions from that round (section 4, item 1). Do not write to `data/panel_loop/` and do not create `data/panel_loop/STOP`.

> **No agent attribution in commits or PRs in this repo.** Commit messages must not end with `Co-Authored-By: …`, a "Generated with" footer or any other attribution line. The owner's memory rule (`no-coauthor-trailer`) applies. Do not rewrite pushed commits to remove old trailers (`33a2f75` and `cd3203e` carry them).

## 1. Goal & Scope
- **Product.** Prophet is an R&D forecasting agent. The package is `prophet_agent` under `src/`; never name it `prophet`. A durable goal loop plans, calls tools (including TimesFM 3), runs sandboxed analytics and writes charts and documents. It is not deployed and not connected to any ERP. Binding invariants: `CLAUDE.md`. Locked decisions: `docs/prophet/ARCHITECTURE.md`. Completion criteria and evidence: `docs/prophet/GOAL.md` (long; read the criteria table and the last few hundred lines).
- **Standing /goal (owner, still in force).** Never stop the audit → refine loop until the best quality ships. Keep running panel rounds. Predictions must account for political, geopolitical, economic, industrial and social drivers with higher validity and depth. Sub-agents must be bounded, durable and must not end partial. Commit and push to `origin/main` autonomously. Cycle: Investigate → Design → Implement → Execute → Test → Evaluate → Audit → Repair → Refine → Revalidate. Use AskUserQuestion only for real decisions. Haiku sub-agents are allowed for bounded fan-out.
- **Active panel** (memory `panel-six-topics`): AURATE (RBA cash rate, 5 yr), EPL (2026/27), GOLD (monthly, 1 yr), SPX (monthly, 2 yr). VNUNEMP and AUUNEMP are skipped by default (`SKIPPED_BY_DEFAULT` in `scripts/workflows/research_panel.py`).
- **Ship gate (not met).** Three consecutive 4/4 rounds on a sha that contains every repair. On `2664800` the rounds were: 162912 (2/4), 180949 (2/4), 203641 (2/4), 224557 (2/4), **013355 (4/4)**, 034555 (2/4), 052218 (3/4), 072935 (1/4). Only one 4/4 round, and it was not followed by two more.
- **Forbidden or fixed constraints.**
  - Do not move the 15 % improvement bar over the best baseline (not met on the synthetic twin).
  - Never present synthetic or expected numbers as observed. Label figures synthetic replay, real staging or measured.
  - Licence and research-use wording lives only in Markdown docs (memory `licence-wording-only-in-docs`; guard `tests/prophet_agent/test_licence_wording_guard.py`).
  - Never print, log, store or commit `nvapi-` keys. `.env` is git-ignored.
  - Do not read the owner's SharePoint (memory `no-sharepoint-access`). Say in reports that the AXION SharePoint guidance was not consulted.
  - `data/` is git-ignored working data. Do not commit it.

## 2. Current State & Changes Made
- **Last code repairs, all pushed to `origin/main`:**
  - `2664800`: each uncovered sports family is a dimension gap, sent as its own lane (`dimension_gaps`, `gap_families` in `src/prophet_agent/research/driver_families.py:246,274`). A `KeyError` from a `json.load` on a saved series names `pl.load_series` (`_hand_parsed_file_hint`, `src/prophet_agent/runtime/goal.py:1907`). A dimension lane that recorded nothing gets one retry (`_lane_recorded`, `goal.py:1253`). Outlier-share regex no longer crosses brackets or commas (`_OUTLIER_CLAIM`, `src/prophet_agent/runtime/contracts.py:2554`).
  - `38d1506`: a bullet under a "not established / missing" heading is not a league claim of use (`_NEG_HEADING`, `_claim_sentences`, `src/prophet_agent/runtime/prediction_quality.py:892,895`).
  - `5e877f8`, `ebf41c9`, `c0a31aa`, `177fd5c`: earlier driver, scenario and industrial/social repairs (see the mission log).
- **Tests added in `2664800`:** `tests/prophet_agent/test_dimension_lanes.py` (sports lanes; one retry; no retry when findings were recorded), `tests/prophet_agent/test_c4_probe_and_hint.py` (`KeyError` hint, with and without a hand parse), `tests/prophet_agent/test_prediction_quality.py` (bullet under a negated heading), `tests/prophet_agent/test_m9_round9_repairs.py` (plateau share before a comma list).
- **Gate:** the earlier session reported 4536 passed, 6 skipped, exit 0 for `2664800`. I did not find a log named for that sha under `data/`, so this is not re-verified here. The commit message and `git log` show no trailer.
- **Mission log:** `docs/prophet/AGENT_PLATFORM_MISSION_18.md` has entries for rounds 172038, 181908 and 193654 (before the `2664800` rounds). Rounds 20261208 to 20261209 are not logged there yet.
- **Latest rounds on `2664800`** (`data/panel_loop/rounds.jsonl`; the record has no mission IDs):
  - `20261209-072935` (123 min): AURATE `done_verified`; EPL `partial_unverified` (`blocked_by_check`, `unverified_figures`); GOLD `partial_unverified` (`blocked_by_check`); SPX `partial_unverified` (`blocked_by_check`, `unverified_figures`).
  - `20261209-052218`: AURATE, EPL, SPX `done_verified`; GOLD `partial_unverified` (`blocked_by_check`, `unverified_figures`).
  - `20261209-034555`: EPL `unverified_figures`; SPX `blocked_by_check`, `unverified_figures`.
  - `20261209-013355`: all four `done_verified` (the only 4/4).
- **Partial missions from round 072935** (in `data/prophet.sqlite`, table `missions`, `created` is epoch seconds; the round window starts at 1796761775 ≈ 07:29 AEDT): `8df665f9` (partial; reason says the forecast "does not yet account" for something, likely fundamentals) and `aa7026ea` (partial; reason says the answer "states something the analysis output does not support", likely unverified figures). Which league each belongs to is not in `rounds.jsonl`; match by `title` or `goal`. Not yet confirmed.
- **Running now:** round `20261209-093233` (missions `05ef2566`, `f0edf099`, `6fb4aab3` were `running` at 10:06; `6992a2ab` was `completed` `done_verified`). Check its `sha` field before reading results.
- **Git/environment (verified 10:06 AEDT):** branch `main`, in sync with `origin/main` at `2664800`.
  - Uncommitted, not mine, do not commit: `.claude/launch.json` (modified), `s.json` (untracked scratch), `docs/prophet/HANDOFF_CODEX.md` (untracked, 2026-12-05 handoff for Codex).
  - This handoff replaces the 2026-12-07 `handoff.md` (commit `6250a7d`). The old version is in git history.
- **Environment:** run Python as `.venv/bin/python` with `PYTHONPATH=src`. Gate: `scripts/check.sh` (5 to 9 minutes; run in the background and wait on the `GATE_EXIT=` line). Use `uv pip install --python .venv/bin/python` (memory `uv-needs-explicit-python`). macOS has no `timeout`. BSD `sed -i` needs `-i ''`.

## 3. Key Decisions & Rationale
- **Mission-level causes, not sentence drops.** The EPL league-claim fix narrows the claim scope (`_claim_sentences`) instead of deleting sentences. Deleting would have removed honest "What is not established" bullets. Source: `38d1506`.
- **Sports fundamentals are per-family gaps.** The old `dimension_gaps` returned nothing for sports, so no researcher ran and `fundamentals_covered` failed. Source: `2664800`; tests in `test_dimension_lanes.py`.
- **Dimension retry is bounded to one.** A second empty lane would hide a planner or tool problem. `dimension:<dim>#retry` gets a note that tells it to call `driver_map` `record`. Source: `goal.py` `_dimension_step`.
- **Reviewer rejection needs value-and-date pairing before it ends a mission.** The RBA finish-reviewer cited 4.35% on 2026-11-30. Stored data gives 4.83 on that date; 4.35 appears only on July and August rows. A plain figure check cannot tell these apart, so this is a design change, not a one-line fix. Judged a reviewer false positive, not yet repaired.
- **No attribution trailer** on this repo's commits (owner rule, memory `no-coauthor-trailer`).

## 4. Failed Attempts & Gotchas
- **Dead end:** planning a fixer that drops sentences from the EPL answer would delete honest bullets. Do not retry; the scope fix is in place.
- **Fixed earlier, watch for regression:** sports returned no dimensions, so the fundamentals check failed with no researcher dispatched. A test that asserted "sports has no dimensions" was replaced.
- **Fixed earlier:** a background gate wrapper `( … ) &` returned at once. Use a Monitor on the log's `GATE_EXIT=` line.
- **Fixed earlier:** the GOLD answer failed `answer_measures_match` because `_OUTLIER_CLAIM` crossed brackets. This was a regex overreach, not a wrong answer.
- **Open, not diagnosed:** `blocked_by_check` now dominates EPL, GOLD, SPX and AURATE across rounds on `2664800`. Its cause is not yet identified in this session. Read each partial mission's full reason before editing.
- **Open:** call-time refusals (`driver_evidence_refusal`, `scenario_evidence_refusal`) are not observable, because rejected calls are not persisted in `tool_calls`.
- **Unverified:** whether the sports lanes ran in a live EPL mission on `2664800`. Check `driver_map` record counts per lane (`child_agent_events` or `tool_calls`).
- **Unverified:** whether the dimension retry ran in a live SPX mission. Same check.

## 5. Next Steps
1. **Diagnose round `20261209-072935`.** Read `missions.answer_json` for `8df665f9` and `aa7026ea` (`data/prophet.sqlite`, read-only). Then identify the league of each, and the cause of `blocked_by_check` and `unverified_figures`. Start with `src/prophet_agent/runtime/prediction_quality.py` and `src/prophet_agent/runtime/grounding.py`.
2. **Read the running round when it finishes.** Check the `sha` field is `26648006…` before counting it. For each mission, record stop reason and contract failures. Record the result in `docs/prophet/AGENT_PLATFORM_MISSION_18.md`, which has no entries for rounds 20261208 to 20261209 yet.
3. **Repair the mission-level cause of each partial mission.** Fix the root cause, add a regression test, run `scripts/check.sh`, and commit and push to `origin/main` (no trailer).
4. **Finish-reviewer value-and-date check (RBA case).** Design a guard that pairs each figure a reviewer cites with its date, checked against stored results, before a reviewer rejection can end a mission. Start with the finish-reviewer code in `goal.py` and `grounding.py`.
5. **SPX combination claim.** The answer presents equal weights as sound, while the backtest ranked drift ahead of TimesFM. Not yet repaired.
6. **Call-time refusal observation.** Find a source for refused calls (candidate: `child_agent_events`), then measure whether planners recover.
7. **Research follow-ups (not adopted, decide before acting):** Temporal retries activities without limit by default, and no compared framework has an "outcome unknown" state (Prophet has one). LangGraph durability depends on mode (exit, async or sync). OpenCode caps automatic resumes at 10 per turn. BoE scenario weights are not published. The IMF WEO (Oct 2026) publishes four 2027 event probabilities with the method unstated. GPR and EPU have no verified out-of-sample result on the six targets.

Definition of done: the next round set on a sha containing every repair shows three consecutive 4/4 rounds, each partial mission's cause is recorded in the mission log, and the gate is green on that sha (run the gate; do not rely on the figure in section 2).

## 6. Relevant Files & Skills
- Inspect first: `src/prophet_agent/runtime/goal.py` (goal loop, `_dimension_step`, `_budget_note`, `_hand_parsed_file_hint`, `_lane_recorded`), `src/prophet_agent/runtime/prediction_quality.py` (`_claim_sentences`, `check_league_claims`, fundamentals gate), `src/prophet_agent/runtime/contracts.py` (`_OUTLIER_CLAIM`, `answer_measures_match`), `src/prophet_agent/research/driver_families.py`.
- Loop state: `data/panel_loop/rounds.jsonl`, `data/panel_loop/loop.log`, `data/panel.loop.log`, `data/prophet.sqlite` (tables `missions`, `tool_calls`, `child_agents`, `child_agent_events`). All git-ignored; read-only queries only.
- Scripts: `scripts/workflows/panel_loop.py` (PID 51377), `scripts/workflows/research_panel.py`, `scripts/workflows/web_sync.py`, `scripts/check.sh`.
- Reference docs: `docs/prophet/GOAL.md`, `docs/prophet/ARCHITECTURE.md`, `docs/prophet/AGENT_PLATFORM_MISSION_18.md`.
- Research outputs from the last session: `reports/Durable subagents and forecast drivers 2.md` and `research_notes/Durable subagents and forecast drivers 2/` (durable subagent lifecycles; institutional driver integration).
- Memory index: `/Users/liamle/.claude/projects/-Users-liamle-Downloads-prophet/memory/MEMORY.md`.
- Skills/tools to load: none needed for the repair loop. Use `anthropic-skills:deep-research` only if item 7 in section 5 is researched further.
