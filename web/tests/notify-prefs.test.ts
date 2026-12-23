import { test } from "node:test";
import assert from "node:assert/strict";
import { notifyContent, parseNotifyPrefs, serializeNotifyPrefs } from "../src/lib/notifyPrefs.ts";

test("notifications are on and show the text by default", () => {
  assert.deepEqual(parseNotifyPrefs(null), { enabled: true, showText: true });
  assert.deepEqual(parseNotifyPrefs("garbage"), { enabled: true, showText: true });
});

test("a saved choice round-trips", () => {
  const p = { enabled: false, showText: false };
  assert.deepEqual(parseNotifyPrefs(serializeNotifyPrefs(p)), p);
});

test("when notifications are off there is no desktop notification", () => {
  assert.equal(notifyContent("Prophet needs you", "Budget?", { enabled: false, showText: true }), null);
});

test("with the text hidden, the body says nothing about the question", () => {
  const c = notifyContent("Prophet needs you", "Should I use the 2026 budget?", { enabled: true, showText: false });
  assert.ok(c);
  assert.equal(c.body.includes("budget"), false);
  assert.equal(c.title, "Prophet needs you");
});

test("with the text shown, the title and body pass through, trimmed to 180 characters", () => {
  const long = "x".repeat(300);
  const c = notifyContent("Answer ready", long, { enabled: true, showText: true });
  assert.ok(c);
  assert.equal(c.body.length, 180);
});
