import { useEffect, useState } from "react";
import { api, type RunTimeStats } from "./api";

// Measured run times from this server's own finished runs, fetched once per page load and shared by every open turn.
let cached: Promise<RunTimeStats> | null = null;

export function useRunTime(): RunTimeStats | null {
  const [stats, setStats] = useState<RunTimeStats | null>(null);
  useEffect(() => {
    let live = true;
    cached ??= api.runTime().catch((err) => {
      cached = null;
      throw err;
    });
    cached.then((s) => live && setStats(s)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  return stats;
}
