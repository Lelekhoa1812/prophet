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
  frequency?: string;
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

export type MatchScore = { scored: number; pending: number; brier: number | null; base_brier: number | null };

export type Scorecard = {
  scored: boolean;
  outcomes?: Record<string, MatchScore>;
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

const PERIOD: Record<string, [string, string]> = {
  daily: ["day", "days"],
  weekly: ["week", "weeks"],
  monthly: ["month", "months"],
  quarterly: ["quarter", "quarters"],
  annual: ["year", "years"],
};

export const BUCKETS = ["0", "1-3", "4-12", "13+"];

// How far ahead a row is, in the series' own periods: "1 to 3 quarters ahead".
export function aheadWords(bucket: string, frequency = "monthly"): string {
  const [one, many] = PERIOD[frequency] ?? PERIOD.monthly;
  if (bucket === "0") return `the same ${one}`;
  if (bucket === "13+") return `13 or more ${many} ahead`;
  return `${bucket.replace("-", " to ")} ${many} ahead`;
}

export async function fetchScorecard(): Promise<Scorecard> {
  const res = await fetch("/api/scorecard", { cache: "no-store" });
  if (!res.ok) throw new Error(`scorecard ${res.status}`);
  return (await res.json()) as Scorecard;
}

// The comparison a person can act on. With too few periods it is said, and the figure is not offered as a verdict.
export function skillWords(skill: number | null, verdict = "scored"): string {
  if (verdict === "too few to judge") return "Too few to judge";
  if (skill === null) return "Nothing to compare with";
  return skill >= 0 ? `${Math.round(skill * 100)}% better` : `${Math.round(-skill * 100)}% worse`;
}

const LEAGUES: Record<string, string> = {
  E0: "Premier League", E1: "Championship", SP1: "La Liga", D1: "Bundesliga", I1: "Serie A", F1: "Ligue 1",
  SC0: "Scottish Premiership", N1: "Eredivisie",
};

// One league's match forecasts in a sentence. The Brier score is the squared miss of the three chances: 0 is perfect.
export function matchLine(league: string, m: MatchScore): string {
  const name = LEAGUES[league] ?? league;
  const waiting = m.pending ? `${m.pending.toLocaleString()} still to be played` : "";
  if (!m.scored || m.brier === null || m.base_brier === null) return `${name}: ${waiting || "nothing to score yet"}.`;
  const better = m.brier < m.base_brier ? "better than" : m.brier > m.base_brier ? "worse than" : "level with";
  return (
    `${name}: ${m.scored.toLocaleString()} ${m.scored === 1 ? "match" : "matches"} scored, Brier score ${m.brier.toFixed(3)}, ` +
    `${better} the usual home/draw/away rates (${m.base_brier.toFixed(3)}; lower is better)` +
    `${waiting ? `; ${waiting}` : ""}.`
  );
}
