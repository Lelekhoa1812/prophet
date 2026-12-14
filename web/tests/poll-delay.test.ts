import assert from "node:assert/strict";
import { test } from "node:test";
import { NOTEBOOK_POLL_MAX_MS, NOTEBOOK_POLL_MIN_MS, nextNotebookDelay } from "../src/lib/pollDelay.ts";

// Audit D8: a notebook that changes polls every 2 s; one that stays the same backs off to 8 s, and a change resets it.
test("a change resets the notebook poll to 2 seconds", () => {
  assert.equal(nextNotebookDelay(true, NOTEBOOK_POLL_MAX_MS), NOTEBOOK_POLL_MIN_MS);
});

test("an unchanged notebook doubles the wait up to 8 seconds", () => {
  let d = NOTEBOOK_POLL_MIN_MS;
  const seen: number[] = [];
  for (let i = 0; i < 5; i++) {
    d = nextNotebookDelay(false, d);
    seen.push(d);
  }
  assert.deepEqual(seen, [4000, 8000, 8000, 8000, 8000]);
});

test("a stored delay below the minimum still backs off from the minimum", () => {
  assert.equal(nextNotebookDelay(false, 0), 4000);
});
