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

// "3 of 6 steps have actuals", and "1 of 1 step has actuals": the noun and the verb follow the horizon, the number the line is about.
export function driftCountsLine(matured: number, horizon: number): string {
  return `${matured} of ${horizon} ${horizon === 1 ? "step has" : "steps have"} actuals`;
}

// "GOLD 3, SPX 1 forecasts recorded", sorted by target. The singular only when one target holds one forecast.
export function recordedLine(recorded: Record<string, number>): string {
  const targets = Object.keys(recorded).sort();
  const one = targets.length === 1 && recorded[targets[0]] === 1;
  return `${targets.map((t) => `${t} ${recorded[t]}`).join(", ")} ${one ? "forecast" : "forecasts"} recorded`;
}

export function rowsLabel(n: number): string {
  return `${n.toLocaleString("en-AU")} ${n === 1 ? "row" : "rows"}`;
}

export function columnsLabel(n: number): string {
  return `${n.toLocaleString("en-AU")} ${n === 1 ? "column" : "columns"}`;
}

// "1 entity", "12 entities": the count with its noun in the right number.
export function countOf(n: number, one: string, many: string): string {
  return `${n.toLocaleString("en-AU")} ${n === 1 ? one : many}`;
}
