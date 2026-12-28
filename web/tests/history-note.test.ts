import { test } from "node:test";
import assert from "node:assert/strict";
import { historyNote } from "../src/lib/forecastChart.ts";

test("a short-history forecast caption keeps the pack's history note", () => {
  const note = "horizon 12 needs at least 32 values to be backtested and the series has 25. The forecast is still delivered.";
  assert.equal(historyNote({ history_note: note }), note);
});

test("a forecast with enough history has no history note", () => {
  assert.equal(historyNote({}), "");
  assert.equal(historyNote(null), "");
});
