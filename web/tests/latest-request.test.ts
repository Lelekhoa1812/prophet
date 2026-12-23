import { test } from "node:test";
import assert from "node:assert/strict";
import { latestGate } from "../src/lib/latestRequest.ts";

test("only the newest request is current; an older one is stale when it answers", () => {
  const gate = latestGate();
  const first = gate.begin();
  const second = gate.begin();
  assert.equal(gate.isCurrent(first), false);
  assert.equal(gate.isCurrent(second), true);
});

test("cancelling makes every request stale, so a switched-away item cannot be written", () => {
  const gate = latestGate();
  const token = gate.begin();
  gate.cancel();
  assert.equal(gate.isCurrent(token), false);
});
