import { test } from "node:test";
import assert from "node:assert/strict";
import { panelHeading, panelAriaLabel } from "../src/lib/panelText.ts";

test("several entities and windows read in the plural", () => {
  assert.equal(panelHeading({ entities: 12, horizon: 6, origins: 4 }), "12 entities backtested, 6 steps ahead, 4 test windows");
});

test("one window is singular", () => {
  assert.equal(panelHeading({ entities: 12, horizon: 6, origins: 1 }), "12 entities backtested, 6 steps ahead, 1 test window");
});

test("one entity and one step are singular", () => {
  assert.equal(panelHeading({ entities: 1, horizon: 1, origins: 1 }), "1 entity backtested, 1 step ahead, 1 test window");
});

test("a missing horizon or window count is left out, not shown as zero", () => {
  assert.equal(panelHeading({ entities: 3, horizon: 0, origins: 0 }), "3 entities backtested");
});

test("the aria label is singular for one entity", () => {
  assert.equal(panelAriaLabel(1), "Results for 1 entity");
  assert.equal(panelAriaLabel(25), "Results for 25 entities");
});
