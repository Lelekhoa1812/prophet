// Which run files the console can preview inline, and how much of a text file it shows.
// Images are not in this list: a run's charts already appear inline as figures.

export const TEXT_PREVIEW_LIMIT = 200 * 1024;
// A page is cut mid-tag if it is shown partly, so HTML gets a larger limit.
export const HTML_PREVIEW_LIMIT = 2 * 1024 * 1024;

export type PreviewKind = "markdown" | "text" | "html" | "none";

export function previewKind(path: string): PreviewKind {
  const dot = path.lastIndexOf(".");
  if (dot <= 0 || dot === path.length - 1) return "none";
  const ext = path.slice(dot + 1).toLowerCase();
  if (ext === "md" || ext === "markdown") return "markdown";
  if (ext === "csv" || ext === "tsv" || ext === "txt") return "text";
  if (ext === "html" || ext === "htm") return "html";
  return "none";
}

// The note shown above a preview that does not carry the whole file; null when it does.
export function clipNote(bytes: number, limit: number = TEXT_PREVIEW_LIMIT): string | null {
  if (bytes <= limit) return null;
  return `Showing the first ${Math.round(limit / 1024)} KB of ${Math.round(bytes / 1024)} KB. Download the file for the rest.`;
}

// The copies of one file across a mission's runs, in run order: a re-run that writes the same path is another version.
export function fileVersions<F extends { path: string }>(
  runs: { run_id: string; files: F[] }[],
  path: string,
): { runId: string; file: F }[] {
  return runs.flatMap((run) => run.files.filter((f) => f.path === path).map((file) => ({ runId: run.run_id, file })));
}
