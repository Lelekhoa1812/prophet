import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { provenanceCaption } from "../src/lib/forecastChart.ts";

test("an unrecorded series is not labelled as the person's own data", () => {
  assert.equal(provenanceCaption("source not recorded"), "Source not recorded");
  assert.equal(provenanceCaption("synthetic (generated, not observed)"), "synthetic (generated, not observed)");
  assert.equal(provenanceCaption(null), "Source not recorded");
});

test("the forecast chart caption uses the provenance label", () => {
  const chart = readFileSync(new URL("../src/components/Results.tsx", import.meta.url), "utf8");
  assert.match(chart, /provenanceCaption/);
  assert.doesNotMatch(chart, />Your data</);
});
