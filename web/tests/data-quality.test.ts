import { test } from "node:test";
import assert from "node:assert/strict";
import { flaggedForecasts } from "../src/lib/dataQuality.ts";

const row = (step: number, data_quality: string[]) => ({ step, horizon: 12, checkable: true, reason: null, data_quality });

test("a forecast with no warnings is not listed, so nothing is shown when every history is clean", () => {
  assert.deepEqual(flaggedForecasts([row(1, []), row(2, [])]), []);
});

test("only forecasts with warnings are listed, in step order", () => {
  const out = flaggedForecasts([row(3, ["a gap"]), row(1, []), row(2, ["filled"])]);
  assert.deepEqual(out.map((f) => f.step), [2, 3]);
});
