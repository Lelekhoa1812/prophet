import assert from "node:assert/strict";
import { test } from "node:test";
import { BUDGET_SPENT_CAUSE, BUDGET_SPENT_HINT, budgetSpent } from "../src/lib/budgetChoices.ts";

test("a checkpoint is budget-spent only when the service offered choices", () => {
  assert.equal(budgetSpent(undefined), false);
  assert.equal(budgetSpent(null), false);
  assert.equal(budgetSpent([]), false);
  assert.equal(budgetSpent([{ id: "raise_budget", label: "Raise", continues: true }]), true);
});

test("the wording points to Settings and says every step is kept", () => {
  assert.match(BUDGET_SPENT_CAUSE, /token budget is used up/);
  assert.doesNotMatch(BUDGET_SPENT_CAUSE, /Every step so far is kept/, "the card adds that sentence; the helper must not repeat it");
  assert.match(BUDGET_SPENT_HINT, /raise its token budget in Settings/);
});
