import { test } from "node:test";
import assert from "node:assert/strict";
import { stopNote, stopReply } from "../src/lib/stopNote.ts";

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

test("a stop the server accepts says it is stopping, and the line stays until the run ends", () => {
  assert.deepEqual(stopReply("cancelling"), { asked: true, note: "Stopping after the current step" });
});

test("a stop that finds the run already over still says so, whatever status the server returns", () => {
  assert.deepEqual(stopReply("completed"), { asked: false, note: "That run had already finished." });
  assert.deepEqual(stopReply("partial"), { asked: false, note: "That run had already finished." });
  assert.deepEqual(stopReply("cancelled"), { asked: false, note: "This question was already stopped." });
  assert.deepEqual(stopReply("something_new"), { asked: false, note: "That run is no longer working." });
  assert.deepEqual(stopReply(""), { asked: false, note: "That run is no longer working." });
});

test("Stop while waiting or running reports that this press stopped the question", () => {
  assert.deepEqual(stopReply("cancelled", "waiting_user"), { asked: false, note: "Stopped." });
  assert.deepEqual(stopReply("cancelled", "running"), { asked: false, note: "Stopped." });
  assert.deepEqual(stopReply("cancelled", "cancelled"), { asked: false, note: "This question was already stopped." });
});
