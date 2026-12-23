import { test } from "node:test";
import assert from "node:assert/strict";
import { pollMs } from "../src/lib/pollPolicy.ts";

test("a visible tab polls at the base rate", () => {
  assert.equal(pollMs({ base: 300, hiddenBase: 3000, hidden: false, failures: 0 }), 300);
});

test("a hidden tab polls at the slower hidden rate", () => {
  assert.equal(pollMs({ base: 300, hiddenBase: 3000, hidden: true, failures: 0 }), 3000);
});

test("repeated errors double the wait each time, up to 30 seconds", () => {
  assert.equal(pollMs({ base: 4000, hiddenBase: 4000, hidden: false, failures: 1 }), 8000);
  assert.equal(pollMs({ base: 4000, hiddenBase: 4000, hidden: false, failures: 2 }), 16000);
  assert.equal(pollMs({ base: 4000, hiddenBase: 4000, hidden: false, failures: 9 }), 30000);
});

test("a hidden tab that also errors keeps backing off", () => {
  assert.equal(pollMs({ base: 15000, hiddenBase: 60000, hidden: true, failures: 1 }), 30000);
});
