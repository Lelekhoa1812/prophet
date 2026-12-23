import { test } from "node:test";
import assert from "node:assert/strict";
import { WORKING_SPEECH_GAP_MS, decideSpeech } from "../src/lib/liveSpeech.ts";

const GAP = WORKING_SPEECH_GAP_MS;

test("the gap between spoken working lines is about 20 seconds", () => {
  assert.equal(GAP, 20_000);
});

test("the first working line is spoken", () => {
  assert.deepEqual(decideSpeech(null, "Planning the next step", 1_000), { say: "Planning the next step" });
});

test("a line that has not changed is not spoken again", () => {
  assert.equal(decideSpeech({ text: "Planning the next step", at: 0 }, "Planning the next step", 90_000), null);
});

test("a change more than the gap after the last spoken line is spoken at once", () => {
  assert.deepEqual(decideSpeech({ text: "Planning the next step", at: 0 }, "Checking the result", GAP), { say: "Checking the result" });
});

test("a change inside the gap waits for the rest of the gap, and is not spoken at once", () => {
  assert.deepEqual(decideSpeech({ text: "Planning the next step", at: 0 }, "Checking the result", 5_000), { wait: GAP - 5_000 });
});

test("a line that changes back to what was last spoken inside the gap is not spoken", () => {
  assert.equal(decideSpeech({ text: "Planning the next step", at: 0 }, "Planning the next step", 5_000), null);
});

test("an empty line is never spoken", () => {
  assert.equal(decideSpeech(null, "", 0), null);
});
