import { test } from "node:test";
import assert from "node:assert/strict";
import { windowReading } from "../src/lib/backtestWindows.ts";

test("one scored window reads as one window", () => {
  assert.equal(windowReading({ windows_total: 1, wins: 1, best_baseline: null }), "TimesFM was closer on 1 of 1 window.");
});
