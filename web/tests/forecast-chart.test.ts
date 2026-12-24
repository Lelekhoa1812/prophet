import { test } from "node:test";
import { matchLine } from "../src/lib/scorecard.ts";
import assert from "node:assert/strict";
import { bandLabel, bandSource, chartAltText, chartLayout, forecastReading, textWidth } from "../src/lib/forecastChart.ts";

// The chart helpers take the number formatter from the caller, so they import nothing from the rest of lib.
const fmt = (v: number) => v.toFixed(2);

// A band is called calibrated only when the config says so. Anything else is a model band that has not been checked
// against past forecasts, and the chart must not call it a likely range.
test("a calibrated band names its held-out coverage", () => {
  assert.equal(bandSource({ band_source: "calibrated", band_coverage: 0.8 }), "calibrated band (held-out coverage 80.0%)");
  assert.equal(bandLabel({ band_source: "calibrated", band_coverage: 0.8 }), "likely range");
});

test("a raw band is not called calibrated or a likely range", () => {
  const source = bandSource(null);
  assert.match(source, /not yet checked against past forecasts/);
  assert.doesNotMatch(source, /calibrated/);
  assert.equal(bandLabel(null), "model range");
});

test("a band widened for a short history says it was widened and not checked", () => {
  const source = bandSource({ band_source: "short_series_widened" });
  assert.match(source, /widened for a short history/);
  assert.match(source, /not checked against past forecasts/);
  assert.doesNotMatch(source, /calibrated/);
  assert.equal(bandLabel({ band_source: "short_series_widened" }), "model range");
});

test("a combination's band says how often it held, and is not called a raw TimesFM band", () => {
  const config = { band_source: "combination", band_coverage: 0.8619, band_windows: 28 };
  assert.equal(bandSource(config), "band of the weighted combination (held 86.2% of outcomes over 28 past windows, aim 80%)");
  assert.equal(bandLabel(config), "likely range");
  assert.equal(bandLabel({ band_source: "combination" }), "model range");
});

test("a band that was checked and kept says how often it held", () => {
  const config = { band_source: "checked", band_coverage: 0.76, band_windows: 4 };
  assert.equal(bandSource(config), "TimesFM band (held 76.0% of outcomes over 4 past windows, aim 80%)");
  assert.equal(bandLabel(config), "model range");
});

test("a band moved to a simple rule's line is not called checked", () => {
  assert.match(bandSource({ band_source: "recentred" }), /moved to the simple rule's line, not checked/);
  assert.equal(bandLabel({ band_source: "recentred" }), "model range");
});

test("the reading names the model range, not a likely range, for an unchecked band", () => {
  assert.equal(forecastReading([10], [8], [12], null, fmt), "The forecast is 10.00. The model range is 8.00 to 12.00.");
  assert.equal(
    forecastReading([10, 12], [8, 9], [12, 15], null, fmt),
    "The forecast moves from 10.00 to 12.00 over 2 periods (up 2.00). By the end, the model range is 9.00 to 15.00.",
  );
});

test("on a 375 px phone the chart labels render at 11 px or more", () => {
  // A 375 px screen leaves about 311 px for the chart inside the page and card padding.
  const layout = chartLayout(311, ["-12,345.67"]);
  assert.equal(layout.W, 311);
  assert.ok(layout.fontSize >= 11, `font size ${layout.fontSize} is below 11`);
});

test("the widest tick label fits in the left margin beside the axis title", () => {
  const labels = ["-1,234,567.89", "400,000.00"];
  const layout = chartLayout(311, labels);
  for (const label of labels) {
    assert.ok(layout.padL - 8 - textWidth(label, layout.fontSize) >= 20, `${label} runs into the axis title`);
  }
});

test("before the width is measured the chart uses its design width", () => {
  assert.equal(chartLayout(0, []).W, 640);
});

test("a chart with a forecast is described by its numbers, not only by its file name", () => {
  assert.equal(
    chartAltText("forecast.png", { point: [10, 12], q10: [8, 9], q90: [12, 15], config: null }, fmt),
    "Forecast chart. The forecast moves from 10.00 to 12.00 over 2 periods (up 2.00). By the end, the model range is 9.00 to 15.00.",
  );
});

test("a chart without forecast data gets a readable name, not a raw file name", () => {
  assert.equal(chartAltText("sales-by-region.png", null, fmt), "Chart: sales by region");
});

test("match forecasts are read as a sentence against the usual rates", () => {
  assert.equal(matchLine("E0", { scored: 0, pending: 3, brier: null, base_brier: null }), "Premier League: 3 still to be played.");
  assert.equal(
    matchLine("E0", { scored: 1, pending: 0, brier: 0.245, base_brier: 0.455 }),
    "Premier League: 1 match scored, Brier score 0.245, better than the usual home/draw/away rates (0.455; lower is better).",
  );
});
