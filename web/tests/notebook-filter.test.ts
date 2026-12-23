import { test } from "node:test";
import assert from "node:assert/strict";
import { filterByTitle } from "../src/lib/notebookFilter.ts";

const rows = [
  { id: "1", title: "Demand forecast" },
  { id: "2", title: "Gold prices" },
  { id: "3", title: "  Unemployment  " },
];

test("an empty or blank query keeps every row", () => {
  assert.equal(filterByTitle(rows, "").length, 3);
  assert.equal(filterByTitle(rows, "   ").length, 3);
});

test("the match ignores case and surrounding spaces in the query", () => {
  assert.deepEqual(filterByTitle(rows, "  GOLD ").map((r) => r.id), ["2"]);
});

test("a title with extra spaces still matches", () => {
  assert.deepEqual(filterByTitle(rows, "unemployment").map((r) => r.id), ["3"]);
});

test("no match gives an empty list", () => {
  assert.equal(filterByTitle(rows, "zzz").length, 0);
});
