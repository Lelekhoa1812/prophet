import assert from "node:assert/strict";
import { test } from "node:test";
import { driftCountsLine, recordedLine } from "../src/lib/panelText.ts";

test("the drift counts line uses the singular for one step", () => {
  assert.equal(driftCountsLine(1, 1), "1 of 1 step has actuals");
  assert.equal(driftCountsLine(1, 6), "1 of 6 steps have actuals");
  assert.equal(driftCountsLine(0, 1), "0 of 1 step has actuals");
  assert.equal(driftCountsLine(3, 3), "3 of 3 steps have actuals");
  assert.equal(driftCountsLine(0, 12), "0 of 12 steps have actuals");
});

test("the recorded line says forecast for a single recorded forecast and forecasts otherwise", () => {
  assert.equal(recordedLine({ SPX: 1 }), "SPX 1 forecast recorded");
  assert.equal(recordedLine({ SPX: 2 }), "SPX 2 forecasts recorded");
  assert.equal(recordedLine({ GOLD: 3, SPX: 1 }), "GOLD 3, SPX 1 forecasts recorded");
  assert.equal(recordedLine({ SPX: 1, EPL: 1 }), "EPL 1, SPX 1 forecasts recorded");
});

import { rowsLabel, columnsLabel } from "../src/lib/panelText.ts";

test("rows and columns are singular for one and use thousands separators otherwise", () => {
  assert.equal(rowsLabel(1), "1 row");
  assert.equal(rowsLabel(0), "0 rows");
  assert.equal(rowsLabel(1234), "1,234 rows");
  assert.equal(columnsLabel(1), "1 column");
  assert.equal(columnsLabel(12), "12 columns");
});

import { countOf } from "../src/lib/panelText.ts";

test("countOf picks the singular only for exactly one", () => {
  assert.equal(countOf(1, "entity", "entities"), "1 entity");
  assert.equal(countOf(0, "entity", "entities"), "0 entities");
  assert.equal(countOf(2500, "model", "models"), "2,500 models");
});
