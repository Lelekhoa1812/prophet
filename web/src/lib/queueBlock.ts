// Why a question cannot be sent while Prophet works. One question may be queued; when one already is, a second is not
// taken, and the reason says so. The person's text stays in the box. Pure, so it can be tested.
export function workingBlockReason(hasQueued: boolean): string {
  if (hasQueued) return "Prophet is working, and a question is already queued. Remove it, or wait for it to be sent, then send this one.";
  return "Prophet is working. Press Enter to queue your next question, then send it now as a note to this run if you like, or Stop to interrupt.";
}
