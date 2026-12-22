import { test } from "node:test";
import assert from "node:assert/strict";
import { focusReturnTarget, reachable, wrapIndex } from "../src/lib/modalFocus.ts";

// Tab stays inside a dialog: it wraps from the last control to the first, and Shift+Tab wraps the other way. Focus that has
// somehow left the dialog comes back in at the nearest end. Between the ends the browser moves focus itself.
test("Tab wraps from the last control to the first, and Shift+Tab from the first to the last", () => {
  assert.equal(wrapIndex(2, 3, false), 0);
  assert.equal(wrapIndex(0, 3, true), 2);
});

test("between the ends the browser's own move stands", () => {
  assert.equal(wrapIndex(0, 3, false), -1);
  assert.equal(wrapIndex(1, 3, true), -1);
});

test("focus outside the dialog is brought back in at the nearest end", () => {
  assert.equal(wrapIndex(-1, 3, false), 0);
  assert.equal(wrapIndex(-1, 3, true), 2);
});

test("a dialog with no controls keeps focus where it is", () => {
  assert.equal(wrapIndex(-1, 0, false), -1);
});

// Settings (2026-12-22): Tab stopped for good at the first control of a closed section, which cannot take focus.
test("a control in a closed section, or a tab reached by arrow keys, is not an end of the tab order", () => {
  const boxes = (n: number) => () => ({ length: n });
  assert.equal(reachable({ tabIndex: 0, getClientRects: boxes(1) }), true);
  assert.equal(reachable({ tabIndex: 0, getClientRects: boxes(0) }), false);
  assert.equal(reachable({ tabIndex: -1, getClientRects: boxes(1) }), false);
});

test("focus returns to the opener only while it is still on the page", () => {
  assert.equal(focusReturnTarget(null), null);
  const removed = { isConnected: false };
  assert.equal(focusReturnTarget(removed), null);
  const opener = { isConnected: true };
  assert.equal(focusReturnTarget(opener), opener);
});
