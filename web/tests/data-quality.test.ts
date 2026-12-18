import { test } from "node:test";
import assert from "node:assert/strict";
import { flaggedForecasts, rowsFor } from "../src/lib/dataQuality.ts";

const row = (step: number, data_quality: string[]) => ({ step, horizon: 12, checkable: true, reason: null, data_quality });

test("a forecast with no warnings is not listed, so nothing is shown when every history is clean", () => {
  assert.deepEqual(flaggedForecasts([row(1, []), row(2, [])]), []);
});

test("only forecasts with warnings are listed, in step order", () => {
  const out = flaggedForecasts([row(3, ["a gap"]), row(1, []), row(2, ["filled"])]);
  assert.deepEqual(out.map((f) => f.step), [2, 3]);
});

test("a list read for another mission is not shown, so a switch never carries warnings across", () => {
  const held = { missionId: "m1", rows: [row(1, ["a gap"])] };
  assert.deepEqual(rowsFor(held, "m2"), []);
  assert.equal(rowsFor(held, "m1"), held.rows);
});

test("no mission means no rows, even when a list is held", () => {
  assert.deepEqual(rowsFor({ missionId: "m1", rows: [row(1, ["a gap"])] }, null), []);
});

test("the last list for the same mission is kept while that mission works", () => {
  const held = { missionId: "m1", rows: [row(1, ["a gap"])] };
  assert.equal(rowsFor(held, "m1"), held.rows);
});
