import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("a notebook question can ask to approve each save or send", () => {
  const view = src("components/NotebookView.tsx");
  assert.match(view, /ApproveActionsToggle/);
  assert.match(view, /approveActions/);
  assert.match(view, /createTurn\([^)]*approveActions/);
});
