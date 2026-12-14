// Which runs in the needs-you list should announce themselves now (roadmap item 2, off-screen part). Pure, so it can be tested.
// `prev` is the set of keys the previous check saw; null means this is the first check, which only records what is waiting.
export type NeedsItem = { id: string; reason?: string; notebook_id: string | null; title: string; notebook_title: string | null };

export function needsKey(it: { id: string; reason?: string }): string {
  return `${it.id}:${it.reason ?? ""}`;
}

export function noticesFor(
  prev: Set<string> | null,
  items: NeedsItem[],
  open: { openMissionId: string | null; openNotebookId: string | null },
): NeedsItem[] {
  if (prev === null) return [];
  return items.filter((it) => {
    if (prev.has(needsKey(it))) return false;
    // A run open on screen announces itself from its answer view, so it is not announced twice here.
    const onScreen = it.notebook_id ? it.notebook_id === open.openNotebookId : it.id === open.openMissionId;
    return !onScreen;
  });
}
