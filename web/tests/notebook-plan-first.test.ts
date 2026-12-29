import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("a notebook question can ask to approve a plan before the first tool runs", () => {
  const view = src("components/NotebookView.tsx");
  assert.match(view, /PlanFirstToggle/);
  assert.match(view, /planFirst/);
  assert.match(view, /createTurn\([^)]*planFirst/);
});
