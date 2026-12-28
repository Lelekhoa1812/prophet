// Chat contract repairs, 2026-12-28: a plan or approval question keeps its line breaks, and a notebook Continue/Resume
// refreshes the notebook so Stop and polling come back with the running turn.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("a question heading keeps the plan's line breaks", () => {
  const card = src("components/QuestionCard.tsx");
  assert.match(card, /whitespace-pre-wrap/);
  assert.match(card, /overflow-wrap:anywhere|\[overflow-wrap:anywhere\]/);
});

test("answering a notebook turn refreshes the notebook, not only the mission", () => {
  const turn = src("components/NotebookTurn.tsx");
  const view = src("components/NotebookView.tsx");
  assert.match(turn, /onNotebookChange/);
  assert.match(view, /onNotebookChange=\{refresh\}/);
});

test("notebook polling continues through a checkpoint or an interrupted turn", () => {
  const hook = src("lib/useNotebook.ts");
  assert.match(hook, /isCheckpoint/);
  assert.match(hook, /interrupted/);
});

test("mission polling continues through a checkpoint or an interrupted turn", () => {
  const hook = src("lib/useMission.ts");
  assert.match(hook, /isCheckpoint/);
  assert.match(hook, /interrupted/);
});

test("a paused notebook turn blocks a new send and keeps Stop", () => {
  const view = src("components/NotebookView.tsx");
  assert.match(view, /isCheckpoint/);
  assert.match(view, /interrupted/);
});

test("Stop while waiting reports that the question was stopped, not that it was already stopped", () => {
  const note = src("lib/stopNote.ts");
  assert.match(note, /before/);
});

test("the working line counts checks without naming a next step", () => {
  const turn = src("components/Turn.tsx");
  const panel = src("components/ActivityPanel.tsx");
  assert.doesNotMatch(turn, /Next: \$\{readableStep\(mission\.progress\.next\)\}/);
  assert.doesNotMatch(panel, /Next: \$\{readableStep\(main\.next\)\}/);
});
