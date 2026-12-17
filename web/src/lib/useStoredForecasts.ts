import { useEffect, useState } from "react";
import { api, type StoredForecast } from "./api";

// The stored forecasts of a mission, read once by the parent and shared by every panel that shows them, so the forecast list is
// not fetched twice. Not fetched while the mission is working; the last list stays until the next read. A failed read gives an
// empty list, so no panel shows a stale or half-loaded state.
export function useStoredForecasts(missionId: string, working: boolean): StoredForecast[] {
  const [rows, setRows] = useState<StoredForecast[]>([]);

  useEffect(() => {
    if (working) return;
    let cancelled = false;
    api
      .forecasts(missionId)
      .then((r) => {
        if (!cancelled) setRows(r);
      })
      .catch(() => {
        if (!cancelled) setRows([]);
      });
    return () => {
      cancelled = true;
    };
  }, [missionId, working]);

  return rows;
}
