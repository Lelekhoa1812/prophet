import { test } from "node:test";
import assert from "node:assert/strict";
import { stopNote } from "../src/lib/stopNote.ts";

test("after the API accepts a stop while the run is still going, the note says it stops after the current step", () => {
  assert.equal(stopNote(true, "running"), "Stopping after the current step");
  assert.equal(stopNote(true, "created"), "Stopping after the current step");
});

test("no note before a stop was requested", () => {
  assert.equal(stopNote(false, "running"), null);
});

test("no note once the run has stopped or finished, even if a request was made", () => {
  assert.equal(stopNote(true, "cancelled"), null);
  assert.equal(stopNote(true, "completed"), null);
});
