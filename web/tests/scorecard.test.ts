import { test } from "node:test";
import assert from "node:assert/strict";
import { aheadWords, skillWords } from "../src/lib/scorecard.ts";

test("a row says how far ahead in the series' own periods", () => {
  assert.equal(aheadWords("1-3"), "1 to 3 months ahead");
  assert.equal(aheadWords("1-3", "quarterly"), "1 to 3 quarters ahead");
  assert.equal(aheadWords("0", "annual"), "the same year");
  assert.equal(aheadWords("13+", "weekly"), "13 or more weeks ahead");
});

test("too few periods is said instead of a percentage", () => {
  assert.equal(skillWords(-0.3, "too few to judge"), "Too few to judge");
  assert.equal(skillWords(0.12), "12% better");
  assert.equal(skillWords(-0.3), "30% worse");
  assert.equal(skillWords(null), "Nothing to compare with");
});
