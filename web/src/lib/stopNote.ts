// The line shown while a stop is waiting for the current step to finish. The API answers "cancelling" to a stop request
// while the run is still going; the note stays only while the run is still working.
export function stopNote(cancelRequested: boolean, status: string): string | null {
  const working = status === "created" || status === "running";
  return cancelRequested && working ? "Stopping after the current step" : null;
}

// What a Stop press tells the person, whatever the server answered. "cancelling" is the only answer that leaves a stop in
// progress; any other answer means the run had already ended, and the person is told that rather than seeing nothing happen.
export function stopReply(status: string, before?: string): { asked: boolean; note: string } {
  if (status === "cancelling") return { asked: true, note: "Stopping after the current step" };
  if (status === "cancelled" && (before === "waiting_user" || before === "running" || before === "created")) {
    return { asked: false, note: "Stopped." };
  }
  if (status === "cancelled") return { asked: false, note: "This question was already stopped." };
  if (["completed", "met", "partial", "failed", "impossible", "completed_with_gaps", "stalled", "outcome_unknown"].includes(status)) {
    return { asked: false, note: "That run had already finished." };
  }
  return { asked: false, note: "That run is no longer working." };
}
