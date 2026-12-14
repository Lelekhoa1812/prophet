// Which runs that were working have now finished, so a person who is away can be told (roadmap item 2, finished part).
// Pure, so it can be tested: `prev` is the status each run had at the last check (null on the first check, which only records).
export type Tracked = { key: string; id: string; status: string | null; title: string; notebookId: string | null };
export type FinishNotice = { id: string; title: string; kind: "answer" | "failed" };

const WORKING = new Set(["created", "running"]);
const ANSWERED = new Set(["completed", "partial"]);
const FAILED = new Set(["failed", "outcome_unknown"]);

export function statusMap(items: Tracked[]): Map<string, string | null> {
  return new Map(items.map((i) => [i.key, i.status]));
}

export function finishNotices(
  prev: Map<string, string | null> | null,
  items: Tracked[],
  open: { openMissionId: string | null; openNotebookId: string | null },
): FinishNotice[] {
  if (prev === null) return [];
  const out: FinishNotice[] = [];
  for (const it of items) {
    const was = prev.get(it.key);
    if (!was || !WORKING.has(was) || !it.status) continue;
    const kind = ANSWERED.has(it.status) ? "answer" : FAILED.has(it.status) ? "failed" : null;
    if (!kind) continue;
    // A run open on screen announces itself from its answer view, so it is not announced twice.
    const onScreen = it.notebookId ? it.notebookId === open.openNotebookId : it.id === open.openMissionId;
    if (onScreen) continue;
    out.push({ id: it.id, title: it.title, kind });
  }
  return out;
}
