import { test } from "node:test";
import assert from "node:assert/strict";
import { draftKey, dropDraft, readDraft, writeDraft } from "../src/lib/composerDraft.ts";

function memory(refuse = false) {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => {
      if (refuse) throw new Error("refused");
      return m.get(k) ?? null;
    },
    setItem: (k: string, v: string) => {
      if (refuse) throw new Error("refused");
      m.set(k, v);
    },
    removeItem: (k: string) => void m.delete(k),
    raw: m,
  };
}

test("each notebook and each forecast keeps its own draft key", () => {
  assert.notEqual(draftKey({ notebookId: "a", missionId: null }), draftKey({ notebookId: "b", missionId: null }));
  assert.notEqual(draftKey({ notebookId: null, missionId: "m1" }), draftKey({ notebookId: null, missionId: "m2" }));
  assert.equal(draftKey({ notebookId: null, missionId: null }), "prophet.draft.quick");
});

test("a draft written for one item is read back for that item only", () => {
  const store = memory();
  const get = () => store;
  writeDraft(get, draftKey({ notebookId: "nb1", missionId: null }), "hello");
  assert.equal(readDraft(get, draftKey({ notebookId: "nb1", missionId: null })), "hello");
  assert.equal(readDraft(get, draftKey({ notebookId: "nb2", missionId: null })), "");
});

test("an empty draft is removed rather than stored", () => {
  const store = memory();
  const get = () => store;
  writeDraft(get, "k", "x");
  writeDraft(get, "k", "   ");
  assert.equal(store.raw.has("k"), false);
});

test("a refused store reads as empty and does not throw", () => {
  const get = () => memory(true);
  assert.equal(readDraft(get, "k"), "");
  assert.equal(writeDraft(get, "k", "x"), false);
  dropDraft(get, "k");
});

test("sending clears the draft", () => {
  const store = memory();
  const get = () => store;
  writeDraft(get, "k", "x");
  dropDraft(get, "k");
  assert.equal(readDraft(get, "k"), "");
});
