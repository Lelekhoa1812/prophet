import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("after a judgement the working line does not name a next step", () => {
  const steps = src("lib/steps.ts");
  assert.equal(steps.includes("Planning the next step"), false);
  assert.match(steps, /if \(last\.eval\) return "/);
});
