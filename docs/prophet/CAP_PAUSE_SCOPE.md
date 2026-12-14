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

## What a spent budget does today (traced 2026-12-14, read-only)

1. The gate refuses a model whose budget is spent (`nim/transport.py`, `_budget_gate`). When every model in the chain is refused,
   the client raises `Exhausted("token budget used up: ...")` (`transport.py` around line 666). No network call is made.
2. The goal loop turns `Exhausted` into `BudgetExceeded("model_service", ...)` (`runtime/goal.py`, `_guarded`, around line 5879).
3. The runner records a **checkpoint** with `which = model_service` and the provider's text (`runtime/runner.py`, around line 324).
   The mission is not failed and no partial answer is delivered from this path.
4. The service then starts the next part **by itself**. `AUTO_CONTINUE_PARTS = None` (no limit on parts), and
   `_wait_for_model_service` waits 60 s doubling per part, capped at 300 s (`api/service.py`, lines 52 to 60 and around 783).
   The part replays the stored steps and calls the model again, which is refused again at once, so the cycle repeats.
5. The owner's note in the same file says a mission runs "until it finishes, waits for the person or is cancelled". Under a spent
   budget it does none of the three quickly: it keeps retrying, every five minutes at most, until a rolling window frees up. A
   30-day window could mean thousands of retries, each adding events to the store. I have read this path but not run it, so the
   count is an estimate from the code.
6. A lane (a sub-agent) that meets a spent budget reports `budget`, which the lead maps to a partial answer (`runtime/goal.py`,
   around line 3728). That is the lane path, not the mission path above.

So the gap is not a silent failure. It is that a budget-spent mission does not ask the person, and it retries without bound.

## What is not built

- **No pause-and-ask at the cap.** Nothing puts a question to the person about the budget. The needs-you list shows the run with
  the reason "budget" only when it is stopped with `budget_exhausted`, and this path never reaches that status.
- **No projection.** The gate acts only once a window is spent. A run that would cross the cap halfway through is not stopped
  beforehand.
- **No bound on the retries.** Nothing stops the automatic parts when the budget stays spent.

## Options

- **A. Pause and ask (recommended).** When the model service fails because a budget is spent (the text "token budget used up"),
  the mission stops as `budget_exhausted` instead of retrying, and puts one structured question to the person: raise this model's
  budget, switch to another model, or stop. The question does not raise any budget itself. Raising a budget is a spend decision,
  so the person's answer is the only thing that changes the setting. The change is small: the `which` value is set apart from a
  network outage in the goal loop, and the service does not auto-continue on it. The top-level path is now traced (above).
- **B. Project and pause early.** Pause when the projected spend of the run would cross the cap, at 95 % or the owner's chosen level.
  More useful, but it guesses a run's cost before it finishes, and the guess can be wrong.
- **C. Keep the current behaviour and say so.** The answer ships partial with a note that the budget was spent. No change, but the
  person is not asked.

## Recommendation

Build A. Today a budget-spent mission retries for as long as the window stays spent, and the person is never asked. A fixes that by
stopping on the budget text and asking, and it reuses the needs-you list and the resume path that already exist. B later, if A
shows runs hitting the cap often.

## Decisions for the owner

0. Confirm the reading: should a budget-spent mission ask the person (A), or keep retrying until the window frees (today)?
1. Option A, B or C?
2. Which options should the question offer: raise the budget, switch model, stop (recommended), or add a fourth?
3. Should a paused run resume automatically when the window frees up, or wait for the person (recommended: wait)?
4. For option B, what share of the cap should trigger the pause (95 % suggested)?

## Risks

- Asking too often makes the notebook noisy. Mitigation: one question per run, and the needs-you list already shows only runs that
  are waiting.
- A raised budget is spend. Mitigation: the question states the amount and the window, and the setting changes only on the
  person's answer.

## Built (2026-12-14): option A, the stop and the wait

- `api/service.py`, `_next_part`: when the newest checkpoint is `model_service` and its detail says "token budget used up", no
  automatic part starts. The mission records `mission.auto_continue_stopped` ("the token budget is used up; waiting for the
  person") and stays at its checkpoint. A network outage still takes the automatic retry path.
- Tests: `tests/prophet_agent/api/test_api.py` (the budget stop, and the unchanged outage retry).
- Structured choices (`api/service.py`, `BUDGET_CHOICES`): a budget-spent checkpoint's snapshot carries `budget_choices`:
  `raise_budget` (change the model's budget in Settings, then continue), `switch_model` (continue_mission with another model),
  `answer_now` and `leave`. Other stops carry none. Each id maps to an action that already exists.
- Console (`web/src/components/Turn.tsx`, `CheckpointCard`; wording in `web/src/lib/budgetChoices.ts`): a budget-spent checkpoint
  says the model's token budget is used up, tells the person to raise it in Settings then Continue, and shows the
  "Continue with another model" menu. Continue and Answer now are unchanged. Web tests and the production build pass.
  Checked in a running browser on a seeded scratch checkpoint (2026-12-14): the wording shows once, the Settings hint shows, and
  the menu lists the enabled models (the check used a scratch-only stub that marked NIM ready in the settings view, because no
  model key is set here). Choosing a model from the menu was not clicked, because it would start a run against the scratch API.
- **Not built:** the question is not put to the person through the question queue, because that needs a running tool call; a
  spent budget is a checkpoint, not a question. Raising the budget stays a Settings action, not a button, because it is a
  spend decision.

## Early refusal (2026-12-14)

- `api/service.py`, `continue_mission`: when the newest checkpoint is a spent token budget and every model the next part could use
  is still over budget, the continue is refused before a part starts (409 with the reason: raise the budget in Settings, or
  continue on another model). A free model in the chain lets it go ahead. An outage checkpoint is never refused this way.
- Tests: `tests/prophet_agent/api/test_api.py` (refused, free-model, and outage paths).
