// The line at the top of a partial answer: its first recorded reason, cut to its first sentence, in plain words. The
// announcement and the answer's own heading both use it, so a screen reader hears what the person sees.

// Shown when an answer stored before reasons were recorded has none. It says so, rather than leaving an empty heading.
export const NO_REASON_WORDS = "Prophet did not record why this answer is partial. Ask again with more detail.";

// The first sentence of a reason. A reason with no full stop is returned whole.
export function firstSentence(text: string): string {
  const t = text.trim().replace(/\s+/g, " ");
  const m = /^(.+?[.!?])(?=\s|$)/.exec(t);
  return m ? m[1] : t;
}

type Reason = { user_reason?: string | null; checks?: { plain: string }[] };

// "Partial answer. <first reason>", or the plain no-reason words when the stored answer names none. When checks failed, the
// first one is the reason: "some required checks did not pass" says nothing the person can act on.
export function partialHeadline(reasons: Reason[]): string {
  const checks = reasons[0]?.checks ?? [];
  if (checks.length > 0) {
    const more = checks.length === 1 ? "" : `, and ${checks.length - 1} more`;
    return `Partial answer: ${checks[0].plain.trim().replace(/\.$/, "")}${more}.`;
  }
  const first = reasons.find((r) => typeof r.user_reason === "string" && r.user_reason.trim() !== "");
  return `Partial answer. ${first?.user_reason ? firstSentence(first.user_reason) : NO_REASON_WORDS}`;
}

// What a listed reason still has to say once the headline has said its part: its own words, and its checks. Both are left out
// when the headline already carries them, so the same sentence is not read twice.
export function reasonDetail<C extends { plain: string }>(headline: string, r: { user_reason?: string | null; checks?: C[] }): { words: string | null; checks: C[] } {
  const checks = r.checks ?? [];
  if (checks.length === 1 && headline.includes(checks[0].plain.trim().replace(/\.$/, ""))) return { words: null, checks: [] };
  const words = (r.user_reason ?? "").trim();
  return { words: words === "" || headline.includes(words) ? null : words, checks };
}
