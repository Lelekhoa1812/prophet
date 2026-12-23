// The unsent text in the composer, kept per notebook or per forecast for this browser session, so switching away and back
// (or a brief offline spell) does not lose it. Storage that refuses reads as empty and writes nothing.
// The store is passed in, so the logic can be tested without a browser.
export type DraftStore = { getItem: (k: string) => string | null; setItem: (k: string, v: string) => void; removeItem: (k: string) => void };
export type DraftStoreGetter = () => DraftStore | null;

export function draftKey(scope: { notebookId: string | null; missionId: string | null }): string {
  if (scope.notebookId) return `prophet.draft.n.${scope.notebookId}`;
  if (scope.missionId) return `prophet.draft.m.${scope.missionId}`;
  return "prophet.draft.quick";
}

export function readDraft(get: DraftStoreGetter, key: string): string {
  try {
    return get()?.getItem(key) ?? "";
  } catch {
    return "";
  }
}

// A blank draft is removed, so the store holds only text that is really waiting to be sent. True when the write stuck.
export function writeDraft(get: DraftStoreGetter, key: string, text: string): boolean {
  try {
    const store = get();
    if (!store) return false;
    if (text.trim() === "") {
      store.removeItem(key);
      return true;
    }
    store.setItem(key, text);
    return true;
  } catch {
    return false;
  }
}

export function dropDraft(get: DraftStoreGetter, key: string): void {
  try {
    get()?.removeItem(key);
  } catch {
    /* a refused store holds nothing to remove */
  }
}
