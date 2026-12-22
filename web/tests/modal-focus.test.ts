import { test } from "node:test";
import assert from "node:assert/strict";
import { focusReturnTarget, nextTabIndex } from "../src/lib/modalFocus.ts";

// Tab stays inside a dialog: it wraps from the last control to the first, and Shift+Tab wraps the other way. Focus that has
// somehow left the dialog comes back in at the nearest end.
test("Tab moves to the next control and wraps to the first after the last", () => {
  assert.equal(nextTabIndex(0, 3, false), 1);
  assert.equal(nextTabIndex(2, 3, false), 0);
});

test("Shift+Tab moves back and wraps to the last control before the first", () => {
  assert.equal(nextTabIndex(2, 3, true), 1);
  assert.equal(nextTabIndex(0, 3, true), 2);
});

test("focus outside the dialog is brought back in at the nearest end", () => {
  assert.equal(nextTabIndex(-1, 3, false), 0);
  assert.equal(nextTabIndex(-1, 3, true), 2);
});

test("a dialog with no controls keeps focus where it is", () => {
  assert.equal(nextTabIndex(-1, 0, false), -1);
});

test("focus returns to the opener only while it is still on the page", () => {
  assert.equal(focusReturnTarget(null), null);
  const removed = { isConnected: false };
  assert.equal(focusReturnTarget(removed), null);
  const opener = { isConnected: true };
  assert.equal(focusReturnTarget(opener), opener);
});
