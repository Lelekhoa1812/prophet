import assert from "node:assert/strict";
import { test } from "node:test";
import { WARN_AT_PCT, usageNote } from "../src/lib/usage.ts";

// Roadmap item 6: warn at a set threshold before the cap, and say so at the cap.
test("nothing is said below the warning level", () => {
  assert.equal(usageNote(0), null);
  assert.equal(usageNote(WARN_AT_PCT - 0.1), null);
});

test("nearly used up from the warning level, used up at the cap", () => {
  assert.equal(usageNote(WARN_AT_PCT), "Nearly used up");
  assert.equal(usageNote(99.9), "Nearly used up");
  assert.equal(usageNote(100), "Budget used up");
  assert.equal(usageNote(130), "Budget used up");
});
