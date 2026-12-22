import assert from "node:assert/strict";
import { test } from "node:test";
import { pollBanner } from "../src/lib/pollBanner.ts";

// "Retrying" is only true while polling still runs. A round that was deleted has stopped polling.
test("no banner when polling is fine", () => {
  assert.equal(pollBanner({ error: null, gone: false }), null);
});

test("a lost connection says it is retrying", () => {
  assert.equal(pollBanner({ error: "Lost contact with the API; retrying", gone: false }), "retrying");
});

test("a deleted round stops polling and does not say retrying", () => {
  assert.equal(pollBanner({ error: "This round no longer exists.", gone: true }), "gone");
});
