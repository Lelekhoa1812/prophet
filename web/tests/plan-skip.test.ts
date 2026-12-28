import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("a plan question offers Approve and a change, and does not offer Skip", () => {
  const card = src("components/QuestionCard.tsx");
  assert.match(card, /header !== ["']Plan["']/);
  assert.match(card, /Approve or change the plan to continue/);
});
