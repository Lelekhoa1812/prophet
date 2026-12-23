import assert from "node:assert/strict";
import { test } from "node:test";
import { connectionNotice, OFFLINE_TEXT, reachable, RESTORED_TEXT } from "../src/lib/connection.ts";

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

test("a browser that says offline is overruled when the server answers", async () => {
  assert.equal(await reachable(false, async () => ({ ok: true })), true);
});

test("offline is believed when the server cannot be reached either", async () => {
  assert.equal(await reachable(false, async () => { throw new TypeError("Failed to fetch"); }), false);
});

test("an online browser is not second-guessed", async () => {
  assert.equal(await reachable(true, async () => { throw new Error("not asked"); }), true);
});
