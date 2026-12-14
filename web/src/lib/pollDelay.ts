// The notebook poll waits 2 s while the notebook is changing and backs off to 8 s while nothing changes (audit D8: it re-fetched
// the whole notebook every 2 s with no cursor). The turn's own events still come through useMission, so only the status of
// sources and turns waits on this poll.
export const NOTEBOOK_POLL_MIN_MS = 2000;
export const NOTEBOOK_POLL_MAX_MS = 8000;

export function nextNotebookDelay(changed: boolean, previous: number): number {
  return changed ? NOTEBOOK_POLL_MIN_MS : Math.min(Math.max(previous, NOTEBOOK_POLL_MIN_MS) * 2, NOTEBOOK_POLL_MAX_MS);
}
