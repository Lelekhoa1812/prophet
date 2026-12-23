import { test } from "node:test";
import assert from "node:assert/strict";
import { sendBlockReason } from "../src/lib/connection.ts";

test("while offline, Send is blocked and the reason says the draft is kept", () => {
  const r = sendBlockReason(false);
  assert.ok(r);
  assert.match(r, /offline/i);
  assert.match(r, /kept/i);
});

test("while online, nothing blocks Send for connection reasons", () => {
  assert.equal(sendBlockReason(true), null);
});
