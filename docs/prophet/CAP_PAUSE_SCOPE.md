# Cap pause and "raise budget?" question: scope (roadmap item 6, the part not built)

Status: scoped 2026-12-14. Not built. Needs the owner's decisions below. AXION SharePoint was not consulted.

## What exists today

- **Budgets** are per model, per window (1, 7 and 30 days), set in Settings (`src/prophet_agent/usage.py`, `Settings.budgets()`).
- **The gate** (`src/prophet_agent/nim/transport.py`, `_budget_gate`) refuses a call to a model whose budget is used up in any
  window. It reads the budget on each call, so a Settings change applies at once.
- **A call cut mid-read** returns the outcome `budget` (`transport.py` around line 1142), or `cut` when text was already released.
- **The web popover** shows "Nearly used up" from 80 % and "Budget used up" at the cap (`web/src/lib/usage.ts`, `WARN_AT_PCT`).
- **Needs-you list:** a run stopped with `budget_exhausted` is listed with the reason "budget" (`api/chat_features.py`,
  `NEEDS_YOU_REASONS`), and `budget_exhausted` is resumable (`api/service.py`, `RESUMABLE_AT_CHECKPOINT`).

## What is not built

1. **No pause-and-ask at the cap.** Nothing asks the person whether to raise the budget. The run is listed, but no question is put to
   them in the notebook.
2. **No projection.** The gate acts only once a window is spent. A run that would cross the cap halfway through is not stopped
   beforehand.
3. **Unverified:** what a budget outcome becomes at the top level of a mission. In `goal.py` the lane status `budget` is mapped to
   `partial` (around line 3728), which would deliver a partial answer rather than pause. I did not trace the top-level path, so this
   is a question to check before building, not a finding.

## Options

- **A. Pause and ask (recommended first).** A mission that meets a spent budget stops as `budget_exhausted` and puts one
  structured question to the person: raise this model's budget, switch to another model, or stop. The question does not raise any
  budget itself. Raising a budget is a spend decision, so the person's answer is the only thing that changes the setting. Needs
  the top-level path verified first (item 3 above).
- **B. Project and pause early.** Pause when the projected spend of the run would cross the cap, at 95 % or the owner's chosen level.
  More useful, but it guesses a run's cost before it finishes, and the guess can be wrong.
- **C. Keep the current behaviour and say so.** The answer ships partial with a note that the budget was spent. No change, but the
  person is not asked.

## Recommendation

Build A, after verifying item 3. It uses the needs-you list and the resume path that already exist, and it keeps the spend decision
with the person. B later, if A shows runs hitting the cap often.

## Decisions for the owner

1. Option A, B or C?
2. Which options should the question offer: raise the budget, switch model, stop (recommended), or add a fourth?
3. Should a paused run resume automatically when the window frees up, or wait for the person (recommended: wait)?
4. For option B, what share of the cap should trigger the pause (95 % suggested)?

## Risks

- Asking too often makes the notebook noisy. Mitigation: one question per run, and the needs-you list already shows only runs that
  are waiting.
- A raised budget is spend. Mitigation: the question states the amount and the window, and the setting changes only on the
  person's answer.
