import { useEffect, useState } from "react";
import { api, type StoredForecast } from "./api";
import { rowsFor } from "./dataQuality";

// The stored forecasts of a mission, read once by the parent and shared by every panel that shows them, so the forecast list is
// not fetched twice. Not fetched while the mission is working; the last list stays until the next read. A failed read gives an
// empty list, so no panel shows a stale or half-loaded state. A list is only returned for the mission it was read for, so a
// panel that moves to another mission never shows the previous mission's list. No mission (null) gives no list.
export function useStoredForecasts(missionId: string | null, working: boolean): StoredForecast[] {
  const [held, setHeld] = useState<{ missionId: string | null; rows: StoredForecast[] }>({ missionId: null, rows: [] });

  useEffect(() => {
    if (working || missionId === null) return;
    let cancelled = false;
    api
      .forecasts(missionId)
      .then((r) => {
        if (!cancelled) setHeld({ missionId, rows: r });
      })
      .catch(() => {
        if (!cancelled) setHeld({ missionId, rows: [] });
      });
    return () => {
      cancelled = true;
    };
  }, [missionId, working]);

  return rowsFor(held, missionId);
}
