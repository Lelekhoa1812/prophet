import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchedAsOf } from "../src/lib/fetchedFile.ts";

test("a fetched file is labelled with the day Prophet retrieved it", () => {
  // Midday UTC, so the day is the same in any timezone from UTC-11 to UTC+12.
  assert.match(fetchedAsOf(Date.UTC(2026, 11, 14, 12, 0, 0) / 1000), /^Fetched 14 Dec 2026$/);
});
