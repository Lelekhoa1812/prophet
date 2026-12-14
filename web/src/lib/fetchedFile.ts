// The as-of label for a file a run fetched (roadmap item 4, provenance): when Prophet retrieved it from its source.
export function fetchedAsOf(created: number): string {
  const day = new Date(created * 1000).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" });
  return `Fetched ${day}`;
}
