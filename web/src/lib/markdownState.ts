// Pure rules for the copy button and the citation chip in Markdown.tsx.

export type CopyStatus = "idle" | "done" | "failed";

export function copyStatusLabel(status: CopyStatus): string {
  if (status === "done") return "Copied";
  if (status === "failed") return "Copy failed";
  return "Copy";
}

// A citation's passage is read when it is opened, unless it is already loaded or is loading. A passage that failed to
// load is read again on the next open, so a failure is not sticky.
export function shouldLoadSpan(opening: boolean, hasData: boolean, loading: boolean): boolean {
  return opening && !hasData && !loading;
}
