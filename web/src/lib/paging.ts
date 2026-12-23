// Paged lists from the API. A paged body is an object with "next_offset" (null on the last page). A bare list carries the
// next offset in an X-Next-Offset header. An API that does not page answers with no next offset, so "Show more" stays hidden.
export type PageRequest = { limit: number; offset: number };

export function nextOffsetOf(body: unknown, headers: Headers | null): number | null {
  if (Array.isArray(body)) {
    const raw = headers?.get("X-Next-Offset");
    if (raw === null || raw === undefined || raw === "") return null;
    const n = Number(raw);
    return Number.isInteger(n) && n >= 0 ? n : null;
  }
  if (body && typeof body === "object" && "next_offset" in body) {
    const n = (body as { next_offset: unknown }).next_offset;
    return typeof n === "number" && Number.isInteger(n) && n >= 0 ? n : null;
  }
  return null;
}

export function pagePath(path: string, page: PageRequest): string {
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}limit=${page.limit}&offset=${page.offset}`;
}

// Rows already shown stay in order; a row that comes again in a later page is shown once.
export function appendPage<T>(shown: T[], more: T[], key: (row: T) => string): T[] {
  const seen = new Set(shown.map(key));
  const out = [...shown];
  for (const row of more) {
    const k = key(row);
    if (!seen.has(k)) {
      seen.add(k);
      out.push(row);
    }
  }
  return out;
}
