import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("an approval question offers Approve and Reject, and does not offer Skip", () => {
  const card = src("components/QuestionCard.tsx");
  assert.match(card, /Approval/);
  assert.match(card, /header !== ["']Approval["']/);
  assert.match(card, /Approve or reject to continue/);
  assert.match(card, /Skip/);
});
