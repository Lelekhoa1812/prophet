import assert from "node:assert/strict";
import test from "node:test";
import { followTop } from "../src/lib/followTop.ts";

test("the start page opens at its top, not at its last card", () => {
  assert.equal(followTop({ onStartPage: true, stick: true, scrollHeight: 967 }), 0);
});

test("a run is followed unless the person scrolled up", () => {
  assert.equal(followTop({ onStartPage: false, stick: true, scrollHeight: 967 }), 967);
  assert.equal(followTop({ onStartPage: false, stick: false, scrollHeight: 967 }), null);
});
