import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const turn = readFileSync(new URL("../src/components/Turn.tsx", import.meta.url), "utf8");

// A long draft used to hide the checklist and elapsed time, so it looked frozen. The progress line stays while drafting.
test("the progress line is kept while a live draft is being written", () => {
  assert.doesNotMatch(turn, /working && !draft/);
});

// The draft label is announced as it changes, so a person using a screen reader hears that the draft is still being written.
test("the draft label is a status region", () => {
  assert.match(turn, /<p[^>]*role="status"[^>]*>\s*Draft being written\. Not yet checked\.\s*<\/p>/);
});
