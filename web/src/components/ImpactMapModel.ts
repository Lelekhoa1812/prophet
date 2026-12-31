// The impact map's shape (runtime/impact_map.py, impact_map_for) and the words the console shows for it. No React here, so the
// node test can read it. Every state is written in words: a direction, a basis and a size are never shown by colour alone.

export type ImpactBasis = "measured" | "published" | "judgement";
export type ImpactConfidence = "high" | "medium" | "low";

export interface ImpactSize {
  sized: boolean;
  text?: string;
  reason?: string;
  low?: number | null;
  high?: number | null;
  point?: number | null;
  unit?: string;
  horizon?: string;
}

export interface ImpactOverlap {
  family: string;
  known: boolean;
}

export interface ImpactFactor {
  family: string;
  name?: string;
  kind: string;
  signal: string;
  direction: string;
  direction_word: string;
  route: string[];
  size: ImpactSize;
  basis: ImpactBasis | null;
  basis_recorded: string | null;
  basis_note: string;
  evidence: string;
  evidence_kind: string;
  traced: boolean;
  /** Figures in the signal that the cited source does not print. */
  unfound?: string[];
  /** Those of them that no call of the run prints. */
  not_in_run?: string[];
  confidence: ImpactConfidence | null;
  confidence_reason: string;
  would_change: string;
  counter: string;
  overlaps: ImpactOverlap[];
  measure: string;
  in_conflict: boolean;
  older_record: boolean;
}

export interface ImpactConflict {
  measure: string;
  place: string;
  unit: string;
  as_of: string;
  values: { value: string; source: string; definition: string }[];
  may_differ: boolean;
  note: string;
}

export interface ImpactCounts {
  factors: number;
  sized: number;
  measured: number;
  published: number;
  judgement: number;
  older_records: number;
  untraced: number;
  figures: number;
  conflicts: number;
}

export interface ImpactMapData {
  empty: boolean;
  factors: ImpactFactor[];
  conflicts: ImpactConflict[];
  notes: string[];
  counts: ImpactCounts;
  lead_note: string | null;
}

const DIRECTION_WORD: Record<string, string> = { up: "Up", down: "Down", mixed: "Mixed", none: "Unclear" };
const DIRECTION_SIGN: Record<string, string> = { up: "▲", down: "▼", mixed: "◆", none: "?" };

/** The direction in words. The symbol is decoration: screen readers read the word. */
export function directionWord(f: Pick<ImpactFactor, "direction" | "direction_word">): string {
  return f.direction_word || DIRECTION_WORD[f.direction] || "Unclear";
}

export function directionSign(f: Pick<ImpactFactor, "direction">): string {
  return DIRECTION_SIGN[f.direction] ?? "?";
}

/** The size in words: the figure with its unit and horizon, or the honest reason it is not sized. */
export function sizeLine(size: ImpactSize | null | undefined): string {
  if (!size) return "Not sized: no size recorded";
  if (!size.sized) return `Not sized: ${size.reason || "no reason given"}`;
  if (size.text) return size.text;
  const lo = size.low ?? size.high ?? size.point;
  return lo == null ? "Sized" : String(lo);
}

/** The basis in words, with the reason it is judgement when it was recorded as something stronger. */
export function basisLine(f: Pick<ImpactFactor, "basis" | "basis_note" | "size">): string {
  if (!f.size?.sized) return "No size, so no basis";
  const word =
    f.basis === "measured"
      ? "Measured in this mission"
      : f.basis === "published"
        ? "Published estimate"
        : "Prophet's judgement";
  return f.basis_note ? `${word} (${f.basis_note})` : word;
}

export function confidenceLine(f: Pick<ImpactFactor, "confidence" | "confidence_reason">): string {
  const base = f.confidence ? `Confidence: ${f.confidence}` : "Confidence: not stated";
  return f.confidence_reason ? `${base}, ${f.confidence_reason}` : base;
}

/** The mark's words for figures the cited source does not print; "" when there are none. */
export function unfoundLine(f: Pick<ImpactFactor, "unfound" | "not_in_run">): string {
  const nowhere = f.not_in_run ?? [];
  const elsewhere = (f.unfound ?? []).filter((x) => !nowhere.includes(x));
  const parts: string[] = [];
  if (elsewhere.length) parts.push(`not in the cited source: ${elsewhere.join(", ")}`);
  if (nowhere.length) parts.push(`not found in this run: ${nowhere.join(", ")}`);
  return parts.join("; ");
}

export function overlapLine(overlaps: ImpactOverlap[]): string {
  if (!overlaps.length) return "None declared";
  return overlaps.map((o) => (o.known ? o.family.replace(/_/g, " ") : `${o.family.replace(/_/g, " ")} (names no factor)`)).join(", ");
}

export function factorName(f: Pick<ImpactFactor, "family" | "name">): string {
  return f.name || f.family.replace(/_/g, " ");
}

/** The counts as one line, for the heading of the map. */
export function countsLine(impact: ImpactMapData): string {
  const c = impact.counts;
  const parts = [`${c.factors} ${c.factors === 1 ? "factor" : "factors"}`, `${c.sized} sized`];
  if (c.conflicts) parts.push(`${c.conflicts} ${c.conflicts === 1 ? "figure conflict" : "figure conflicts"}`);
  if (c.older_records) parts.push(`${c.older_records} older ${c.older_records === 1 ? "record" : "records"} without routes or sizes`);
  return parts.join(", ");
}

/** A route as numbered steps from cause to effect. */
export function routeSteps(f: Pick<ImpactFactor, "route">): string[] {
  return (f.route || []).filter((s) => s.trim() !== "");
}

export function evidenceHref(evidence: string): string | null {
  return /^https?:\/\//.test(evidence) ? evidence : null;
}

export function conflictLine(c: ImpactConflict): string {
  return c.note;
}
