import { test } from "node:test";
import assert from "node:assert/strict";
import { bandLabel, bandSource } from "../src/lib/forecastChart.ts";

// A panel series whose pack did not record which band it drew is not called a raw TimesFM band: the chart says the band
// source was not recorded, and calls the range a model range.
test("a band whose source was not recorded says so, and is not called raw or checked", () => {
  const source = bandSource({ band_source: "not_recorded" });
  // The caption is "Band source: <this>.", so the words are not said twice.
  assert.equal(source, "not recorded");
  assert.doesNotMatch(source, /raw|TimesFM|calibrated|checked/);
  assert.equal(bandLabel({ band_source: "not_recorded" }), "model range");
});

test("a pooled model's band is named as that, not as a moved TimesFM band", () => {
  assert.match(bandSource({ band_source: "pooled" }), /pooled model/);
  assert.doesNotMatch(bandSource({ band_source: "pooled" }), /TimesFM/);
  assert.match(bandSource({ band_source: "pooled_blend" }), /pooled model.*TimesFM|TimesFM.*pooled model/);
  assert.equal(bandLabel({ band_source: "pooled" }), "model range");
});
