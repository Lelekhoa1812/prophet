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

// "Partial answer. <first reason>", or the plain no-reason words when the stored answer names none.
export function partialHeadline(reasons: { user_reason?: string | null }[]): string {
  const first = reasons.find((r) => typeof r.user_reason === "string" && r.user_reason.trim() !== "");
  return `Partial answer. ${first?.user_reason ? firstSentence(first.user_reason) : NO_REASON_WORDS}`;
}
