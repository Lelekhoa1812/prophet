import { test } from "node:test";
import assert from "node:assert/strict";
import { bandLabel, bandSource } from "../src/lib/forecastChart.ts";

// A panel series whose pack did not record which band it drew is not called a raw TimesFM band: the chart says the band
// source was not recorded, and calls the range a model range.
test("a band whose source was not recorded says so, and is not called raw or checked", () => {
  const source = bandSource({ band_source: "not_recorded" });
  assert.equal(source, "band source not recorded");
  assert.doesNotMatch(source, /raw|TimesFM|calibrated|checked/);
  assert.equal(bandLabel({ band_source: "not_recorded" }), "model range");
});
