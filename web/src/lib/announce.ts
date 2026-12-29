// The one line a screen reader hears for a change in an answer, and the desktop notification that goes with it. Each moment
// is announced once, on the change into it. The first view of an answer announces nothing, so opening an old one is quiet.
export type AnnounceSeen = { status: string; answered: boolean; writing: boolean; partial?: boolean };
export type AnnounceNow = {
  status: string;
  answered: boolean;
  writing: boolean;
  // Set when the answer is partial: its headline, with the first reason in plain words (lib/partialAnswer.ts).
  partial?: { text: string } | null;
  // What the person kept when they stopped: "draft" (partial, unchecked), "complete" (checked before the stop), or null.
  stoppedKept: "draft" | "complete" | null;
};
export type Announcement = { text: string; notify?: string };

// isCheckpoint is passed in (the answer view supplies the one from utils) so this module has no runtime imports to resolve.
export function announcementFor(
  prev: AnnounceSeen | null,
  now: AnnounceNow,
  isCheckpoint: (status: string) => boolean,
): Announcement | null {
  if (!prev) return null;
  if (now.status === "waiting_user" && prev.status !== "waiting_user") {
    return { text: "Prophet needs your answer to continue.", notify: "Prophet needs your answer" };
  }
  if (isCheckpoint(now.status) && !isCheckpoint(prev.status)) {
    return { text: "Paused at a checkpoint. Continue or answer now." };
  }
  if (now.status === "cancelled" && prev.status !== "cancelled") {
    if (now.stoppedKept === "draft") return { text: "Stopped. The answer so far is below. It was not checked and may be incomplete." };
    if (now.stoppedKept === "complete") return { text: "Stopped. The answer below was complete and checked before the stop." };
    return { text: "You stopped this question." };
  }
  if (now.writing && !prev.writing) return { text: "Writing the answer." };
  // A partial answer is not "ready": it is announced as partial, with its first reason, once, on the change into it.
  if (now.partial && !prev.partial && now.status !== "cancelled") {
    return { text: now.partial.text, notify: now.partial.text };
  }
  if ((now.status === "failed" || now.status === "outcome_unknown") && prev.status !== now.status) {
    return { text: "Prophet stopped before this question finished.", notify: "Prophet couldn't finish" };
  }
  // A stopped answer can gain its text after the stop. It is not "ready", so it is not announced as ready.
  if (now.answered && !prev.answered && now.status !== "cancelled") {
    return { text: "Prophet finished this question.", notify: "Answer ready" };
  }
  return null;
}
