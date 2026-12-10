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

// Until this server has finished enough runs of its own, the caller's fallback (the documented measured range) is shown.
export function runTimeSentence(stats: RunTimeStats | null, fallback: string): string {
  if (!stats || stats.median_s == null || stats.p90_s == null) return fallback;
  const m = (s: number) => Math.max(1, Math.round(s / 60));
  return `Runs here took a median of about ${m(stats.median_s)} minutes, and 9 in 10 finished within about ${m(stats.p90_s)} minutes (${stats.runs} runs measured).`;
}
