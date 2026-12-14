import assert from "node:assert/strict";
import { test } from "node:test";
import { needsKey, noticesFor, type NeedsItem } from "../src/lib/needsNotice.ts";

const run = (id: string, reason: string, notebook: string | null = null): NeedsItem => ({
  id, reason, notebook_id: notebook, title: `run ${id}`, notebook_title: notebook ? "Book" : null,
});

// Roadmap item 2 (off-screen part): a run that starts to need the person is announced once, unless it is open on screen.
test("the first check only records what is already waiting", () => {
  assert.deepEqual(noticesFor(null, [run("a", "question")], { openMissionId: null, openNotebookId: null }), []);
});

test("a newly waiting run that is not open is announced; one already seen is not", () => {
  const prev = new Set([needsKey(run("a", "question"))]);
  const items = [run("a", "question"), run("b", "paused")];
  const out = noticesFor(prev, items, { openMissionId: null, openNotebookId: null });
  assert.deepEqual(out.map((i) => i.id), ["b"]);
});

test("a run open on screen is not announced here, since its answer view announces it", () => {
  const items = [run("m1", "question"), run("n1", "question", "nb1")];
  const out = noticesFor(new Set(), items, { openMissionId: "m1", openNotebookId: "nb1" });
  assert.deepEqual(out, []);
  const other = noticesFor(new Set(), items, { openMissionId: "x", openNotebookId: "nb2" });
  assert.deepEqual(other.map((i) => i.id), ["m1", "n1"]);
});

test("a change of reason on the same run is a new event", () => {
  const prev = new Set([needsKey(run("a", "question"))]);
  const out = noticesFor(prev, [run("a", "budget")], { openMissionId: null, openNotebookId: null });
  assert.deepEqual(out.map((i) => i.reason), ["budget"]);
});
