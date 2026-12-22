import { test } from "node:test";
import assert from "node:assert/strict";
import { copyStatusLabel, shouldLoadSpan } from "../src/lib/markdownState.ts";

test("the copy button says when a copy failed, not just 'Copy' again", () => {
  assert.equal(copyStatusLabel("idle"), "Copy");
  assert.equal(copyStatusLabel("done"), "Copied");
  assert.equal(copyStatusLabel("failed"), "Copy failed");
});

// A citation whose passage could not be read must be read again the next time it is opened: a failure is not sticky.
test("a citation is read on each open until its passage has loaded", () => {
  assert.equal(shouldLoadSpan(true, false, false), true);
  assert.equal(shouldLoadSpan(false, false, false), false);
  assert.equal(shouldLoadSpan(true, true, false), false);
  assert.equal(shouldLoadSpan(true, false, true), false);
});
