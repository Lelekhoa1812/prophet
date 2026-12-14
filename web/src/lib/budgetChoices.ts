// The choices a checkpoint offers when the model's token budget is used up (docs/prophet/CAP_PAUSE_SCOPE.md). The service
// sends them in the mission snapshot as budget_choices; every other stop sends none.

export type BudgetChoice = { id: string; label: string; continues: boolean };

export function budgetSpent(choices?: BudgetChoice[] | null): boolean {
  return (choices?.length ?? 0) > 0;
}

// The card adds "Every step so far is kept." after this, so the helper does not repeat it.
export const BUDGET_SPENT_CAUSE = "This model's token budget is used up, so Prophet has stopped calling it.";

export const BUDGET_SPENT_HINT =
  "To keep going on this model, raise its token budget in Settings, then Continue. Or continue on another model below.";
