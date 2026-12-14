import { test } from "node:test";
import assert from "node:assert/strict";
import { noteEditable, noteStatusLine } from "../src/lib/noteStatus.ts";

test("an unread note on a working or paused run can be changed; a read one cannot", () => {
  assert.equal(noteEditable({ delivered: null }, true, false), true);
  assert.equal(noteEditable({ delivered: null }, false, true), true);
  assert.equal(noteEditable({ delivered: 1700000000 }, true, false), false);
  assert.equal(noteEditable({ delivered: null }, false, false), false);
});

test("the status line tells the truth for each state", () => {
  assert.equal(noteStatusLine({ delivered: 1 }, false, false), "Note read by Prophet");
  assert.equal(noteStatusLine({ delivered: null }, true, false), "Note: Prophet reads it at its next step");
  assert.equal(noteStatusLine({ delivered: null }, false, true), "Note: Prophet reads it when the run continues");
  assert.equal(noteStatusLine({ delivered: null }, false, false), "Note: the run ended before reading it");
});
