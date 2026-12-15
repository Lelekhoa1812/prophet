import assert from "node:assert/strict";
import { test } from "node:test";
import { connectionNotice, OFFLINE_TEXT, RESTORED_TEXT } from "../src/lib/connection.ts";

// Offline state of the chat states spec: the person learns they are offline before a send fails, and the return is announced.
test("going offline from online shows the offline line once", () => {
  const n = connectionNotice(true, false);
  assert.deepEqual(n, { tone: "offline", text: OFFLINE_TEXT });
});

test("a repeat offline event is quiet, so the line is not announced again", () => {
  assert.equal(connectionNotice(false, false), null);
});

test("returning online after offline says so", () => {
  assert.deepEqual(connectionNotice(false, true), { tone: "restored", text: RESTORED_TEXT });
});

test("a repeat online event is quiet", () => {
  assert.equal(connectionNotice(true, true), null);
});

test("the offline line says what still works: unsent text stays in this browser", () => {
  assert.match(OFFLINE_TEXT, /stays in this browser/);
  assert.match(OFFLINE_TEXT, /until you reconnect/);
});
