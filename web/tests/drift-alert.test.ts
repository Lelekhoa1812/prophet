import { test } from "node:test";
import assert from "node:assert/strict";
import { parseActuals, verdictLabel } from "../src/lib/drift.ts";

test("one actual per line, in step order, and a blank or dash line is a step not yet happened", () => {
  const r = parseActuals("10\n\n-\n7.5", 4);
  assert.deepEqual(r, { ok: true, values: [10, null, null, 7.5] });
});

test("commas work as well as line breaks, and trailing blanks are ignored", () => {
  assert.deepEqual(parseActuals("3, 4 ,5\n\n", 5), { ok: true, values: [3, 4, 5] });
});

test("a value that is not a number is refused with its position", () => {
  const r = parseActuals("3\nabc\n5", 5);
  assert.equal(r.ok, false);
  assert.match(r.ok ? "" : r.error, /Step 2/);
});

test("more actuals than the forecast has steps is refused", () => {
  const r = parseActuals("1\n2\n3", 2);
  assert.equal(r.ok, false);
  assert.match(r.ok ? "" : r.error, /2 steps/);
});

test("an empty box is refused rather than sent", () => {
  assert.equal(parseActuals("  \n ", 5).ok, false);
});

test("each verdict has plain wording and no verdict key leaks through", () => {
  assert.equal(verdictLabel("too_narrow"), "Band too narrow");
  assert.equal(verdictLabel("too_wide"), "Band too wide");
  assert.equal(verdictLabel("in_band"), "Consistent with the band");
  assert.equal(verdictLabel("too_early"), "Too early to judge");
  assert.equal(verdictLabel("something_new"), "Unknown verdict");
});

test("a tiny p-value reads as below a thousandth, not as zero", async () => {
  const { fmtPValue } = await import("../src/lib/drift.ts");
  assert.equal(fmtPValue(0), "p < 0.001");
  assert.equal(fmtPValue(0.0004), "p < 0.001");
  assert.equal(fmtPValue(0.0412), "p = 0.041");
});

test("a tracked forecast says how many steps arrived from its source run, or why it is not tracked", async () => {
  const { trackedReading } = await import("../src/lib/drift.ts");
  const base = { step: 1, horizon: 12, tracked: true, reason: null, drift: null };
  assert.equal(trackedReading({ ...base, new_steps: 0 }), "Tracked from the source run: no new actuals yet.");
  assert.equal(trackedReading({ ...base, new_steps: 3 }), "3 of 12 steps arrived from the source run.");
  assert.equal(
    trackedReading({ ...base, tracked: false, new_steps: 0, reason: "the source is shorter than the history" }),
    "Not tracked (the source is shorter than the history)",
  );
});

test("only the newest check's answer is shown: an older one that lands late is ignored", async () => {
  const { latestOnly } = await import("../src/lib/drift.ts");
  const gate = latestOnly();
  const first = gate.start();
  const second = gate.start();
  assert.equal(gate.current(first), false);
  assert.equal(gate.current(second), true);
  gate.start();                       // a change of forecast or actuals starts a new round and invalidates the old one
  assert.equal(gate.current(second), false);
});

test("the band a forecast is checked against is named in plain words, delivered or TimesFM", async () => {
  // Real store: 27 of 27 forecasting missions hold a delivered band and none a TimesFM one, so the panel must say which it checks.
  const { sourceLabel } = await import("../src/lib/drift.ts");
  assert.equal(sourceLabel("delivered"), "delivered band");
  assert.equal(sourceLabel("timesfm"), "TimesFM band");
});

test("a single tracked step reads as one step, with no plural left over", async () => {
  const { trackedReading } = await import("../src/lib/drift.ts");
  const base = { tracked: true, reason: null, horizon: 1 };
  assert.equal(trackedReading({ ...base, new_steps: 1 }), "1 of 1 step arrived from the source run.");
  assert.equal(trackedReading({ ...base, horizon: 12, new_steps: 3 }), "3 of 12 steps arrived from the source run.");
});

test("unchecked forecasts with different reasons each say their own reason, with a count", async () => {
  const { uncheckedReading } = await import("../src/lib/drift.ts");
  assert.equal(uncheckedReading([]), null);
  assert.equal(uncheckedReading(["it has no forecast steps to check"]), "1 other stored forecast cannot be checked: it has no forecast steps to check.");
  assert.equal(
    uncheckedReading(["lumpy demand: its band sits on a median", "lumpy demand: its band sits on a median"]),
    "2 other stored forecasts cannot be checked: lumpy demand: its band sits on a median.",
  );
  assert.equal(
    uncheckedReading(["lumpy demand: its band sits on a median", "it has no 10 to 90 percent band"]),
    "2 other stored forecasts cannot be checked: 1 (lumpy demand: its band sits on a median); 1 (it has no 10 to 90 percent band).",
  );
  assert.equal(uncheckedReading([null]), "1 other stored forecast cannot be checked: no reason recorded.");
});
