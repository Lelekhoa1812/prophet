// The as-of label for an uploaded notebook source (roadmap item 4, provenance). An upload is a snapshot of the file as it
// was added: there is no address to fetch it from again, so the label says how to update it instead of offering a refresh.
export function snapshotAsOf(created: number): string {
  const day = new Date(created * 1000).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" });
  return `Snapshot as of ${day}`;
}

export const SNAPSHOT_HINT = "Uploaded files are snapshots. To update one, upload a new copy.";
