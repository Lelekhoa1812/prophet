// The estimate of how long a run takes, in words. It comes from this server's own finished runs when there are enough of them,
// and otherwise from the longest recent research run that was measured. It is always labelled as an estimate.

// Shown until this server has finished enough runs of its own. Measured over the owner's 60 finished research runs on 2026-12-23:
// median 45 minutes, 9 in 10 within 95.
export const MEASURED_FALLBACK = "Estimate: a research run usually takes about 45 minutes, and most finish within about 95. Actual times vary with the question.";

type Stats = { runs: number; median_s: number | null; p90_s: number | null };

export function runTimeSentence(stats: Stats | null, fallback: string = MEASURED_FALLBACK): string {
  if (!stats || stats.median_s == null || stats.p90_s == null) return fallback;
  const m = (s: number) => Math.max(1, Math.round(s / 60));
  return `Estimate: runs here took a median of about ${m(stats.median_s)} minutes, and 9 in 10 finished within about ${m(stats.p90_s)} minutes (${stats.runs} runs measured).`;
}
