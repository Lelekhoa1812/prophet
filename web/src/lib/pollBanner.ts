// The connection line for the open round. "retrying" only while polling still runs; a round that no longer exists has
// stopped polling, so it gets its own words. Pure, so it can be tested.
export type PollState = { error: string | null; gone: boolean };

export function pollBanner(state: PollState): "retrying" | "gone" | null {
  if (state.gone) return "gone";
  return state.error ? "retrying" : null;
}
