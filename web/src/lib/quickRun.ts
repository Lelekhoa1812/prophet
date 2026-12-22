// A quick answer is a mission whose budget mode is "quick". Its "Try again" and rerun must start another quick answer.
export function isQuickRun(budget: Record<string, unknown> | null | undefined): boolean {
  return budget?.mode === "quick";
}
