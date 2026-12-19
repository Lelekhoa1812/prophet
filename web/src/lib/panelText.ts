// The first line over a panel backtest table. A count of one is singular. A horizon or window count that is missing or zero
// is left out, never shown as "0".
export function panelHeading(run: { entities: number; horizon?: number | null; origins?: number | null }): string {
  const parts = [`${run.entities} ${run.entities === 1 ? "entity" : "entities"} backtested`];
  if (run.horizon) parts.push(`${run.horizon} ${run.horizon === 1 ? "step" : "steps"} ahead`);
  if (run.origins) parts.push(`${run.origins} test ${run.origins === 1 ? "window" : "windows"}`);
  return parts.join(", ");
}

export function panelAriaLabel(entities: number): string {
  return `Results for ${entities} ${entities === 1 ? "entity" : "entities"}`;
}
