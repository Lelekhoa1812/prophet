import { test } from "node:test";
import assert from "node:assert/strict";
import { SNAPSHOT_HINT, snapshotAsOf } from "../src/lib/sourceSnapshot.ts";

test("an uploaded source is labelled as a snapshot with the day it was added", () => {
  // Midday UTC, so the day is the same in any timezone from UTC-11 to UTC+12.
  const label = snapshotAsOf(Date.UTC(2026, 11, 14, 12, 0, 0) / 1000);
  assert.match(label, /^Snapshot as of 14 Dec 2026$/);
});

test("the hint says how to update a snapshot, and offers no refresh", () => {
  assert.match(SNAPSHOT_HINT, /upload a new copy/);
  assert.doesNotMatch(SNAPSHOT_HINT, /refresh/i);
});
