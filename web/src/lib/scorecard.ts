// The forecast scorecard, as the API writes it: skill against a no-change guess, measured from files on this computer.
// Reads only; the daily refresh runs inside the API. Figures are measured, not synthetic.

export type ScoreBucket = {
  forecasts: number;
  steps: number;
  target_months: number;
  coverage: number;
  mae: number;
  interval_score: number;
  no_change_mae: number | null;
  skill: number | null;
  verdict: string;
};

export type ScoreTarget = {
  forecasts: number;
  steps_scored: number;
  steps_pending: number;
  excluded_published: number;
  target_months: number;
  buckets: Record<string, ScoreBucket>;
  verdict: string;
};

export type Revision = { target: string; month: string; first_value: number; revised_value: number; seen: string };

export type RefreshState = {
  last_success_at: number | null;
  last_attempt_at: number | null;
  next_attempt_at: number | null;
  failures: number | null;
  last_error: string | null;
};

export type Scorecard = {
  scored: boolean;
  targets: Record<string, ScoreTarget>;
  names: Record<string, string>;
  min_target_months: number;
  recorded: Record<string, number>;
  not_scorable: Record<string, { recorded: number; reason: string }>;
  unscored_sources: Record<string, string>;
  observed_to: Record<string, string>;
  revisions: Revision[];
  scored_at: string | null;
  refresh: RefreshState;
};

export const BUCKET_WORDS: [string, string][] = [
  ["0", "same month"],
  ["1-3", "1 to 3 months ahead"],
  ["4-12", "4 to 12 months ahead"],
  ["13+", "13 or more months ahead"],
];

export async function fetchScorecard(): Promise<Scorecard> {
  const res = await fetch("/api/scorecard", { cache: "no-store" });
  if (!res.ok) throw new Error(`scorecard ${res.status}`);
  return (await res.json()) as Scorecard;
}

// "too few to judge" is the API's own verdict text; a bucket with enough distinct target-months reads "scored".
export function verdictWords(verdict: string): string {
  return verdict === "too few to judge" ? "Too few to judge" : "Scored";
}

export function skillWords(skill: number | null): string {
  if (skill === null) return "no no-change guess to compare with";
  return skill >= 0 ? `${Math.round(skill * 100)}% better than no change` : `${Math.round(-skill * 100)}% worse than no change`;
}
