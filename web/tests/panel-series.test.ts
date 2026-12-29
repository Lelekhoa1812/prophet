import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { NO_FORECAST_TEXT, panelChartInput, type PanelSeries } from "../src/lib/panelSeries.ts";

const series: PanelSeries = {
  name: "Auckland",
  history: [1, 2, 3, 4],
  point: [5, 6],
  q10: [4, 5],
  q90: [6, 7],
  provenance_label: "ABS, Cat 6401.0",
};

test("a panel series becomes the chart's history and forecast, with its band", () => {
  const { history, fc } = panelChartInput(series)!;
  assert.deepEqual(history, [1, 2, 3, 4]);
  assert.deepEqual(fc.point, [5, 6]);
  assert.deepEqual(fc.q10, [4, 5]);
  assert.deepEqual(fc.q90, [6, 7]);
  assert.equal(fc.q50, null);
});

test("a panel series carries the source the pack recorded, not a source it lacks", () => {
  assert.equal(panelChartInput(series)!.fc.provenance_label, "ABS, Cat 6401.0");
  assert.equal(panelChartInput({ ...series, provenance_label: null })!.fc.provenance_label, null);
});

test("a panel series whose band source the pack did not record says so, not that it is a raw TimesFM band", () => {
  const { config } = panelChartInput(series)!.fc;
  assert.deepEqual(config, { band_source: "not_recorded" });
});

test("a series with no forecast points gives no chart input", () => {
  assert.equal(panelChartInput({ ...series, point: [] }), null);
});

test("a series with no forecast says so in words rather than drawing nothing", () => {
  assert.equal(NO_FORECAST_TEXT, "No forecast for this series.");
  const picker = readFileSync(new URL("../src/components/Results.tsx", import.meta.url), "utf8");
  assert.match(picker, /NO_FORECAST_TEXT/);
});

test("a panel series draws the band the run recorded for it, and says not recorded when there is none", () => {
  const banded = { ...series, config: { band_source: "combination", band_coverage: 0.86, band_windows: 28 } };
  assert.deepEqual(panelChartInput(banded)!.fc.config, { band_source: "combination", band_coverage: 0.86, band_windows: 28 });
  assert.deepEqual(panelChartInput({ ...series, config: null })!.fc.config, { band_source: "not_recorded" });
});
