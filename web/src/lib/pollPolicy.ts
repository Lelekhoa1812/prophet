// How long a poll waits before its next request. A hidden tab polls less often (its page is not on screen), and repeated
// failures back off by doubling, up to 30 seconds, so a dead API is not hammered.
export const POLL_ERROR_CAP_MS = 30000;

export function pollMs(p: { base: number; hiddenBase: number; hidden: boolean; failures: number; cap?: number }): number {
  const start = p.hidden ? Math.max(p.base, p.hiddenBase) : p.base;
  if (p.failures <= 0) return start;
  const cap = p.cap ?? POLL_ERROR_CAP_MS;
  return Math.min(cap, start * 2 ** Math.min(p.failures, 10));
}
