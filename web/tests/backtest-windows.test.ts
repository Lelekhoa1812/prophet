import { test } from "node:test";
import assert from "node:assert/strict";
import { windowReading, fmtMase } from "../src/lib/backtestWindows.ts";

test("the reading counts TimesFM's wins over the windows it could be scored on", () => {
  const block = { windows_total: 6, wins: 4, best_baseline: "last_value" } as const;
  assert.equal(windowReading(block), "TimesFM was closer on 4 of 6 windows (best simple rule: last value).");
});

test("with no scored windows there is no reading", () => {
  assert.equal(windowReading({ windows_total: 0, wins: 0, best_baseline: null }), null);
});

test("a missing baseline name is said plainly, not guessed", () => {
  assert.equal(windowReading({ windows_total: 2, wins: 1, best_baseline: null }), "TimesFM was closer on 1 of 2 windows.");
});

test("MASE shows three decimals and a missing value shows a dash", () => {
  assert.equal(fmtMase(0.8), "0.800");
  assert.equal(fmtMase(null), "–");
  assert.equal(fmtMase(Number.NaN), "–");
});

test("a window where the two MASEs are equal is a tie, not a win for the simple rule", async () => {
  const { closerLabel } = await import("../src/lib/backtestWindows.ts");
  assert.equal(closerLabel(1.0, 1.0, false), "Tie");
  assert.equal(closerLabel(0.9, 1.0, true), "TimesFM");
  assert.equal(closerLabel(1.1, 1.0, false), "Simple rule");
  assert.equal(closerLabel(null, 1.0, null), "–");
});
