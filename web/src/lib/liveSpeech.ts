// Which working line a screen reader should hear, and when. The working line changes at every step, so it is spoken at most
// once per meaningful change, and not again within the gap. A change inside the gap waits for the gap to pass.
export const WORKING_SPEECH_GAP_MS = 20_000;

export type Spoken = { text: string; at: number };
export type SpeechDecision = { say: string } | { wait: number } | null;

// Decide, at time `now` (ms), what to do with the current working line given the line last spoken. null: nothing to say.
export function decideSpeech(last: Spoken | null, current: string, now: number): SpeechDecision {
  if (current === "") return null;
  if (last && last.text === current) return null;
  if (!last) return { say: current };
  const left = last.at + WORKING_SPEECH_GAP_MS - now;
  return left <= 0 ? { say: current } : { wait: left };
}
