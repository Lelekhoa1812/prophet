import assert from "node:assert/strict";
import { test } from "node:test";
import { noteToSave } from "../src/lib/runNote.ts";

// A note is saved once. When Continue fails and is tried again, the note already saved is not sent a second time.
test("a new note is saved, trimmed", () => {
  assert.equal(noteToSave("  check Q3 ", null), "check Q3");
});

test("a note already saved is not saved again on retry", () => {
  assert.equal(noteToSave("check Q3", "check Q3"), null);
});

test("an edited note after a saved one is a new note", () => {
  assert.equal(noteToSave("check Q4", "check Q3"), "check Q4");
});

test("an empty note saves nothing", () => {
  assert.equal(noteToSave("   ", null), null);
});
