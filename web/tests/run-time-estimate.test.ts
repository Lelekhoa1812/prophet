import { test } from "node:test";
import assert from "node:assert/strict";
import { MEASURED_FALLBACK, runTimeSentence } from "../src/lib/runTimeEstimate.ts";

test("with no live measurement, the estimate says it is an estimate and carries the longest recent run", () => {
  assert.equal(runTimeSentence(null, MEASURED_FALLBACK), MEASURED_FALLBACK);
  assert.match(MEASURED_FALLBACK, /^Estimate/);
  assert.match(MEASURED_FALLBACK, /usually takes about 45 minutes/);
  assert.doesNotMatch(MEASURED_FALLBACK, /29 minutes/);
});

test("with live measurements, the estimate is the median and the 9-in-10 time, labelled as an estimate", () => {
  const text = runTimeSentence({ runs: 58, median_s: 540, p90_s: 1_740 }, MEASURED_FALLBACK);
  assert.equal(text, "Estimate: runs here took a median of about 9 minutes, and 9 in 10 finished within about 29 minutes (58 runs measured).");
});

test("a measurement with no median or 9-in-10 time falls back to the stated estimate", () => {
  assert.equal(runTimeSentence({ runs: 0, median_s: null, p90_s: null }, MEASURED_FALLBACK), MEASURED_FALLBACK);
});
