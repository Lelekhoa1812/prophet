import { test } from "node:test";
import assert from "node:assert/strict";
import { panelChartInput, type PanelSeries } from "../src/lib/panelSeries.ts";

const series: PanelSeries = {
  name: "Auckland",
  history: [1, 2, 3, 4],
  point: [5, 6],
  q10: [4, 5],
  q90: [6, 7],
};

test("a panel series becomes the chart's history and forecast, with its band", () => {
  const { history, fc } = panelChartInput(series);
  assert.deepEqual(history, [1, 2, 3, 4]);
  assert.deepEqual(fc.point, [5, 6]);
  assert.deepEqual(fc.q10, [4, 5]);
  assert.deepEqual(fc.q90, [6, 7]);
  assert.equal(fc.q50, null);
  assert.equal(fc.config, null);
});

test("a series with no forecast points gives no chart input", () => {
  assert.equal(panelChartInput({ ...series, point: [] }), null);
});
