import type { StoredForecast } from "./api";

// The stored forecasts whose history had warnings, in step order. A forecast with none is not listed, so an empty list
// means nothing is shown at all.
export function flaggedForecasts(rows: StoredForecast[]): StoredForecast[] {
  return rows.filter((f) => f.data_quality.length > 0).sort((a, b) => a.step - b.step);
}
