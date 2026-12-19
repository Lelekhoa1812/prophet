// Plain wording for the per-window view of a backtest: how many windows TimesFM was closer on, and a MASE that reads at
// a glance. Logic: a count is only stated over windows that could be scored, and a baseline name is shown in words, never
// guessed when it is missing.

export type WindowBlockSummary = { windows_total: number; wins: number; best_baseline: string | null };

export function windowReading(block: WindowBlockSummary): string | null {
  if (block.windows_total <= 0) return null;
  const base = block.best_baseline ? ` (best simple rule: ${block.best_baseline.replace(/_/g, " ")})` : "";
  return `TimesFM was closer on ${block.wins} of ${block.windows_total} ${block.windows_total === 1 ? "window" : "windows"}${base}.`;
}

export function fmtMase(v: number | null | undefined): string {
  return v == null || !Number.isFinite(v) ? "–" : v.toFixed(3);
}

// The window blocks a panel may show for one mission: only blocks read for that same mission. A panel that keeps its last
// blocks across a change of mission would otherwise show the previous mission's windows while the new blocks load.
export function blocksFor<B>(held: { missionId: string | null; blocks: B[] }, missionId: string | null): B[] {
  return missionId !== null && held.missionId === missionId ? held.blocks : [];
}

// Who was closer on one window. Equal MASEs are a tie: neither side was closer, so neither is named. A window with no
// scored comparison gives a dash.
export function closerLabel(timesfmMase: number | null | undefined, baselineMase: number | null | undefined, timesfmWins: boolean | null | undefined): string {
  if (timesfmWins == null) return "–";
  if (timesfmMase != null && baselineMase != null && timesfmMase === baselineMase) return "Tie";
  return timesfmWins ? "TimesFM" : "Simple rule";
}
