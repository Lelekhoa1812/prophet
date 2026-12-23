// The line shown while a stop is waiting for the current step to finish. The API answers "cancelling" to a stop request
// while the run is still going; the note stays only while the run is still working.
export function stopNote(cancelRequested: boolean, status: string): string | null {
  const working = status === "created" || status === "running";
  return cancelRequested && working ? "Stopping after the current step" : null;
}
