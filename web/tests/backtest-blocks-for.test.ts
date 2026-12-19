import { test } from "node:test";
import assert from "node:assert/strict";
import { blocksFor } from "../src/lib/backtestWindows.ts";

const block = { step: 1, horizon: 12, series: null, windows: [] } as const;

test("blocks read for one mission are not shown for another, so a switch never carries the previous mission's windows", () => {
  const held = { missionId: "m1", blocks: [block] };
  assert.deepEqual(blocksFor(held, "m2"), []);
});

test("blocks read for the same mission are kept while that mission works", () => {
  const held = { missionId: "m1", blocks: [block] };
  assert.equal(blocksFor(held, "m1"), held.blocks);
});

test("no mission means no blocks, even when a list is held", () => {
  assert.deepEqual(blocksFor({ missionId: "m1", blocks: [block] }, null), []);
});
