import assert from "node:assert/strict";
import { test } from "node:test";
import { cellHolds, citedRows, figuresIn } from "../src/lib/citedTable.ts";

const ROWS = [["Sep 2026", "3.8", "1,240"], ["Dec 2026", "3.5", "1,310"]];

test("the row that holds the sentence's figure is marked, and only that cell", () => {
  const out = citedRows(ROWS, "Inflation was 3.8% in September 2026");
  assert.equal(out.found, true);
  assert.deepEqual(out.rows.map((r) => [r.index, r.marked]), [[0, [false, true, false]]]);
});

test("a year is not a match, and no match says so", () => {
  assert.deepEqual(figuresIn("in 2026"), []);
  const out = citedRows(ROWS, "in 2026 it was 9.9%");
  assert.equal(out.found, false);
  assert.equal(out.rows.length, 2);
});

test("thousands separators and signs do not hide a match", () => {
  assert.equal(cellHolds("$1,240", figuresIn("1240 dwellings")), true);
  assert.equal(cellHolds("\u22120.4%", figuresIn("fell by 0.4%")), true);
  assert.equal(cellHolds("Table 3.8 notes", figuresIn("3.8%")), false);
});
