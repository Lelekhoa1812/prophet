import { test } from "node:test";
import assert from "node:assert/strict";
import { firstSentence, partialHeadline, reasonDetail, NO_REASON_WORDS } from "../src/lib/partialAnswer.ts";

test("the reason shown at the top is its first sentence, in plain words", () => {
  assert.equal(
    firstSentence("The history has only 14 months, so the seasonal pattern is not checked.  More data would help."),
    "The history has only 14 months, so the seasonal pattern is not checked.",
  );
  assert.equal(firstSentence("A reason with no full stop"), "A reason with no full stop");
});

test("the headline names the first recorded reason", () => {
  const reasons = [{ user_reason: "Two checks failed." }, { user_reason: "Another reason." }];
  assert.equal(partialHeadline(reasons), "Partial answer. Two checks failed.");
});

test("a partial answer with no stored reason says so plainly, not an empty heading", () => {
  assert.equal(partialHeadline([]), `Partial answer. ${NO_REASON_WORDS}`);
  assert.equal(partialHeadline([{ user_reason: "   " }]), `Partial answer. ${NO_REASON_WORDS}`);
  assert.match(NO_REASON_WORDS, /did not record why/);
});

test("a failed check is the headline, and the same words are not repeated below it", () => {
  const one = { user_reason: "Some required checks did not pass, so the answer is partial.", checks: [{ plain: "the forecast was not compared with a simple baseline" }] };
  const line = partialHeadline([one]);
  assert.equal(line, "Partial answer: the forecast was not compared with a simple baseline.");
  assert.deepEqual(reasonDetail(line, one), { words: null, checks: [] });
  const two = { ...one, checks: [...one.checks, { plain: "no file was made" }] };
  const both = partialHeadline([two]);
  assert.equal(both, "Partial answer: the forecast was not compared with a simple baseline, and 1 more.");
  assert.equal(reasonDetail(both, two).checks.length, 2);
  const plain = { user_reason: "Prophet ran out of time." };
  assert.equal(reasonDetail(partialHeadline([plain]), plain).words, null);
});
