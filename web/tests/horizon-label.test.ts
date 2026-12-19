import { test } from "node:test";
import assert from "node:assert/strict";
import { horizonLabel, stepCount } from "../src/lib/drift.ts";

test("a single step is singular, and several steps are plural", () => {
  assert.equal(stepCount(1), "1 step");
  assert.equal(stepCount(3), "3 steps");
  assert.equal(horizonLabel(1), "1 step ahead");
  assert.equal(horizonLabel(12), "12 steps ahead");
});

test("a forecast with no steps says so, rather than reading 0 steps ahead", () => {
  assert.equal(horizonLabel(0), "no steps ahead");
});
