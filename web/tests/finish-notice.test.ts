import assert from "node:assert/strict";
import { test } from "node:test";
import { type Tracked, finishNotices, statusMap } from "../src/lib/finishNotice.ts";

const run = (id: string, status: string | null, notebookId: string | null = null): Tracked => ({
  key: `${notebookId ? "n" : "m"}:${id}`, id, status, title: `run ${id}`, notebookId,
});
const none = { openMissionId: null, openNotebookId: null };

// Roadmap item 2, finished part: a run that was working and has finished is announced once, unless it is open on screen.
test("the first check only records statuses", () => {
  assert.deepEqual(finishNotices(null, [run("a", "completed")], none), []);
});

test("working to completed is an answer, working to failed is a failure", () => {
  const prev = statusMap([run("a", "running"), run("b", "running")]);
  const out = finishNotices(prev, [run("a", "completed"), run("b", "failed")], none);
  assert.deepEqual(out, [{ id: "a", title: "run a", kind: "answer" }, { id: "b", title: "run b", kind: "failed" }]);
});

test("a run that was already finished, or is still working, is not announced", () => {
  const prev = statusMap([run("a", "completed"), run("b", "running")]);
  assert.deepEqual(finishNotices(prev, [run("a", "completed"), run("b", "running")], none), []);
});

test("a run open on screen is not announced here", () => {
  const prev = statusMap([run("m1", "running"), run("n1", "running", "nb1")]);
  const items = [run("m1", "completed"), run("n1", "completed", "nb1")];
  assert.deepEqual(finishNotices(prev, items, { openMissionId: "m1", openNotebookId: "nb1" }), []);
  assert.deepEqual(finishNotices(prev, items, { openMissionId: "x", openNotebookId: "nb2" }).map((n) => n.id), ["m1", "n1"]);
});

test("a waiting run is not a finish: the needs-you notice covers it", () => {
  const prev = statusMap([run("a", "running")]);
  assert.deepEqual(finishNotices(prev, [run("a", "waiting_user")], none), []);
});
