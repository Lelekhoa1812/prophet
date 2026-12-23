// The sidebar search: a title matches when it contains the query, ignoring case and the spaces around either side.
export function filterByTitle<T extends { title: string }>(rows: T[], query: string): T[] {
  const q = query.trim().toLowerCase();
  if (q === "") return rows;
  return rows.filter((r) => r.title.trim().toLowerCase().includes(q));
}
