import assert from "node:assert/strict";
import { test } from "node:test";
import { isQuickRun } from "../src/lib/quickRun.ts";

// "Try again" on a failed quick answer must start another quick answer, not a full forecast run.
test("a quick answer is recognised from its budget mode", () => {
  assert.equal(isQuickRun({ mode: "quick" }), true);
});

test("a forecast run is not a quick answer", () => {
  assert.equal(isQuickRun({ mode: "forecast" }), false);
  assert.equal(isQuickRun({}), false);
  assert.equal(isQuickRun(null), false);
  assert.equal(isQuickRun(undefined), false);
});
