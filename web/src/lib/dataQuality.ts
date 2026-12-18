import type { StoredForecast } from "./api";

// The stored forecasts whose history had warnings, in step order. A forecast with none is not listed, so an empty list
// means nothing is shown at all.
export function flaggedForecasts(rows: StoredForecast[]): StoredForecast[] {
  return rows.filter((f) => f.data_quality.length > 0).sort((a, b) => a.step - b.step);
}

// The rows a panel may show for one mission: only a list read for that same mission. A panel that keeps its last list
// across a change of mission would otherwise show the previous mission's warnings while the new list loads.
export function rowsFor(held: { missionId: string | null; rows: StoredForecast[] }, missionId: string | null): StoredForecast[] {
  return missionId !== null && held.missionId === missionId ? held.rows : [];
}
