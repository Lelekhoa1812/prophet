# Handoff: Prophet quality delivery, session of 28–29 December 2026

_Written: 2026-12-29 (UTC+11). Focus for next session: general continuation of the active goal. Read `takeover.md` for the
ordered next steps._

**Start here:** `main` is `origin/main` at `4163b930` (clean tree). The 550B planner still returns HTTP 404 on all seven key
slots. The fallback comparison is half done on a temporary API on port 8018. First action: check the batch logs, judge the
runs, and ask the owner about the chain. Do not change `NIM_DEFAULT_CHAIN` without the owner's answer.

**Previous handoff:** this file replaces the 28 December handoff ("Prophet quality work while the main model is down"). The
earlier version is in git history at `caccba68` (`git show caccba68:handoff.md`). The owner chose "replace" on 29 December.

## 1. Goal & Scope
- Objective (the active goal, verbatim in spirit): continue Prophet quality delivery until the project is handed over at
  excellent quality. Keep agentic research on non-direct factors (economic, political, social consequences). Audit and refine
  UI/UX, data analytics and TimesFM control. Run a few harder research missions. Surgically cut rigid, deterministic process
  gates while keeping fact checks. Use TDD with ADR, DoD and TODO logs. Ask before critical decisions. Swarm grok-4.7-high
  subagents as needed. Never enable fast-mode. Commit and push to `origin/main` as work lands. Verify every deliverable against
  repo evidence before marking complete.
- **Goal status: active, not complete.** Section 4 lists what is not done.
- Out of scope, standing: do not touch port 8010, `data/panel_loop/`, launchd `com.prophet.panelloop`, or the owner's SharePoint.
  Do not deploy. Do not move the 15 % TimesFM bar. Never print `nvapi-` keys or `.env` secrets.

## 2. Current State & Changes Made
- **Git:** `main` = `origin/main` = `4163b930`. Clean tree. Commits since `5bd347ae` (25) are in `git log 5bd347ae..HEAD`,
  including side-task commits by another agent: `19eb7d9c`, `d872a8c9`, `2272604b`, `5dc53ed9`.
- **Completed this session (each verified against repo evidence):**
  - API route coverage: `API.md` now documents the 42 served routes it had missed, in "Other routes, by area". Gate test
    `tests/prophet_agent/api/test_api_md_covers_every_route.py` passes. Commit `6e048454`.
  - Process gates loosened in two playbooks: `src/prophet_agent/skills/data_sources.md` (search_open_data is "the usual route",
    not a gate) and `src/prophet_agent/skills/profile_data.md` (profile recorded in the ledger; the scan is "a safe look", not an
    order). Fact checks kept ("never guess a code", "do not ignore the loader's report"). Tests:
    `tests/prophet_agent/test_playbook_gates_are_advice.py` (4) and an updated pin in `tests/prophet_agent/test_m9_planner_routing.py`.
    Commit `417bb53e`.
  - Fallback comparison, pilot (2 goals, 1 run each): note `docs/prophet/FALLBACK_COMPARISON_20261229.md`, commits `1b58fda7`
    and `4163b930`.
  - Full offline gate on the tree of `417bb53e`: pytest 6,461 passed, 6 skipped, 0 failed; node tests 292 of 292; typecheck
    passed; corpus check PASS (345 re-checked, 1,102 kept but not reviewed). Log: `/tmp/check_gate.log` and
    `/tmp/prophet-gate/gate-head.log` (tmp files; may not survive a reboot).
  - Earlier in the 28 December round (already pushed): driver_map record unwrap and `judgement` kind (`42c1d485`), Stop closes a
    paused turn (`c9ffe6fb`), panel series source labels (`a8d0acb2`), Approve actions narrowed (`ec15a072`), process notes
    reworded (`eb15ca26`), transmission table cap and observed-level labels (`b236faf2`, `68adb2a1`, `7e11c8ce`), panel
    series picker (`ae5581e5`).
- **Running now (live, check before acting):**
  - Comparison batch 1 (8 missions, managed shell `730299`, log `data/evidence/cmp_20261229/cmp_r1.log`). Two of eight done at
    handoff: GLM S&P 500 completed and verified (22 min, 20 iterations); 120B Premier League partial, unverified (25 min, 60
    iterations). Batch 2 (another 8) starts automatically after batch 1 (`cmp_r2.log`).
  - API on port 8018 (listener PID `86996`, managed shell `730298`). It exists only for the comparison.
  - Port 8010 (PID `64413`): panel loop. Do not touch.
  - Port 8017 (PID `6416`): a server started 13:39 today, on older code. Owner not confirmed. Seven missions in
    `data/prophet.sqlite` are not final (`running` or `waiting_user`). Their owners are not confirmed.
- **Files changed this session that matter:**
  - `docs/prophet/FALLBACK_COMPARISON_20261229.md` (new): the pilot comparison and its limits.
  - `docs/prophet/QUALITY_LOOP_20261228.md`: 28 December quality loop; not updated this session.
  - `src/prophet_agent/skills/data_sources.md`, `src/prophet_agent/skills/profile_data.md`: two playbook gates softened.
  - `API.md`, `tests/prophet_agent/api/test_api_md_covers_every_route.py`: route coverage.
  - `takeover.md` (new, this session), `handoff.md` (replaced).
- **Git-ignored evidence (under `data/`, keep, do not commit):**
  - `data/evidence/cmp_20261229/runs/` — pilot runs (2 goals, 1 run each, 4 files).
  - `data/evidence/cmp_20261229/runs_r1/` — batch 1 results as they finish.
  - `data/evidence/cmp_20261229/compare.py` — runner (port 8018, 409 on `/continue` tolerated, 75-minute poll cap).
  - `data/evidence/cmp_20261229/judge.py` — blind fixed-judge scorer plus a deterministic `future_dates` check.
  - `data/evidence/cmp_20261229/server.log`, `server2.log` — API logs for port 8018.
- **Graph:** `graphify update .` run after the code and test edits; `graphify-out/` is current.

## 3. Key Decisions & Rationale
Owner decisions, in the order given (each from an `AskQuestion` round):
- **Approve actions copy:** "honest copy" — the Approve control says what it actually pauses (notebook table saves and sends),
  and the home screen no longer offers it. Why: the owner chose not to widen approval. Source: `ec15a072`, `API.md`.
- **Sized-row labelling:** "keep the number, label it 'current level, not an effect'". Why: a current observed value is not a
  size of a push. Source: `68adb2a1`.
- **Workspace:** the Prophet repo at `/Users/liamle/Downloads/prophet`.
- **Panel chart:** a series picker (one interactive chart per series). Source: `ae5581e5`.
- **Fallback comparison, first round:** "run the smaller version first" (2 goals, 1 run each). Done: pilot.
- **Fallback comparison, second round:** "run the bigger comparison: four goals, two runs each, one fixed judge". In progress.
- **Chain order:** not decided. The owner has not approved moving GLM 5.3 Flash ahead of the 120B. Ask again after the bigger
  run is judged.
- **Trailers:** leave the `Co-authored-by: Grok Build` trailers on `84801d22` and `a8d0acb2`. Do not force-push.
- **Handoff files (29 December):** replace the old `handoff.md` (old content kept in git history at `caccba68`), and commit and
  push both `handoff.md` and `takeover.md` to `origin/main`.
- Standing (from earlier sessions, still in force):
  - Keep the 550B as default; rotate keys before falling back; no Claude as fallback (owner, 28 December).
  - Facts block, wording and coverage are advice; the model plans coverage and the judge weighs it (owner).
  - Panel loop uses free search only; paid cap 400 a day for the owner's own missions; console writes from 8010 only
    (5173 with `PROPHET_CONSOLE_DEV=1`); keep all database detail; labelled judgement figures allowed.
  - Model prices live in Settings, under a collapsed Advanced section.
  - Fast-mode stays off.
- **A FreeRouter key was offered in chat on 28 December. It was not used or stored, and must not be written to any file.**

## 4. Failed Attempts & Gotchas
- **Background children die when a command ends.** Servers and runners started with plain `&` or `nohup` were killed. Start
  them in a managed background shell (`block_until_ms: 0`); the long gate job survived that way.
- **Killing a managed shell wrapper stops its server.** It worked as a stop, but find the listening Python PID with `lsof`
  first.
- **`timeout` is not installed** on this Mac. Use the managed shell instead.
- **`git rev-parse --short A B`** fails on two refs. Run it once per ref.
- **Comparison runner:** `/continue` returns 409 while a run is still going. Tolerate it and keep polling. Earlier runner
  died on that 409.
- **Judge limits:** the nano-omni judge gave overall 4 to the GLM S&P 500 answer that dates a measured close 2026-12-31 (after
  the run date). Do not trust `overall` alone; read `future_dates` and the answers.
- **Pilot results are n=1 per cell.** Do not rank the models on the pilot.
- **The 550B still answers HTTP 404** (probe, 29 December, all seven slots). It is the default in the chain.
- **Gate timing:** `scripts/check.sh` takes about 27 minutes (pytest about 15, corpus about 28). Run it in a managed
  background shell.
- **zsh word splitting:** `pytest $FILES` passes one argument. Use `${=FILES}`.
- **The shared database** has live missions from the panel loop. A new server on the same database runs the same sweep. It only
  marks expired leases, so live missions are not affected, but check before running a second server.
- **Editing `contracts.py`, `prediction_quality.py`, `grounding.py`, `goal.py`, `driver_quality.py` or `market_block.py`**
  changes the check set. Rescore with `scripts/variance_repeats.py --rescore`, review `corpus_check`, and commit `--update`.
- **Unverified:** whether the 120B's S&P 500 MAE error (0.0267 index points, see the note) is one error or a pattern. One run only.
- **Unverified:** planner adoption of `magnitude_kind` on new missions. Not checked on a live mission.
- **Not verified in a browser:** the panel series picker and the removed Approve toggle on home. Only offline tests cover them.

## 5. Next Steps
Full ordered list with commands, done-tests and owner gates is in `takeover.md`. Summary:
1. Check batches 1 and 2 (`data/evidence/cmp_20261229/cmp_r*.log`). Judge with `data/evidence/cmp_20261229/judge.py`.
2. Add a "Larger run" section to `docs/prophet/FALLBACK_COMPARISON_20261229.md`. Commit and push.
3. Stop the port 8018 listener after batch 2 ends. Leave 8010 and the 8017 question for the owner.
4. Ask the owner about the chain order with `AskQuestion`. Do not change `NIM_DEFAULT_CHAIN` without the answer.
5. Work the goal's open items: about 40 process-order sites, API wording gaps, console UI items, browser checks, the
   owner items from the side-task handover (payload size, production OpenMP, a time budget for the loopback check, the
   1,102 unreviewed corpus missions, no hosted CI, text-only controls).
6. Run the harder research missions the goal asks for, and the TimesFM, UI/UX and analytics audits. None was done in this
   session beyond what is listed here.
7. Write ADR, DoD and TODO logs under `docs/prophet/`. Only commit messages and the comparison note exist so far.

**Definition of done (for the goal):** every requirement in section 1 is proven against current repo evidence. Not done yet.

## 6. Relevant Files & Skills
- Inspect first: `takeover.md` (next steps), `docs/prophet/FALLBACK_COMPARISON_20261229.md` (comparison),
  `docs/prophet/QUALITY_LOOP_20261228.md` (28 December loop), `docs/prophet/ARCHITECTURE.md` (locked decisions),
  `docs/prophet/GOAL.md` (completion criteria).
- Code: `src/prophet_agent/nim/providers.py` (chain at lines 22–28), `src/prophet_agent/runtime/goal.py` (loop notes),
  `src/prophet_agent/api/app.py` (routes), `src/prophet_agent/skills/` (playbooks).
- Evidence (git-ignored): `data/evidence/cmp_20261229/`, earlier `data/evidence/round6-live/`.
- Reference: `CLAUDE.md` (commands and invariants), `scripts/check.sh` (gate).
- Skills to load: `continuous-refine-loop` and `ask-before-deciding` for the goal loop; `handoff` only to rewrite this file.
  `graphify` is required before code exploration and `graphify update .` after code edits (see the repo's graphify rule).
