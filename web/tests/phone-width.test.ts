// Seen at 375 px on a finished gold forecast (2026-12-22): a dropdown is as wide as its longest option, the page column grew to fit
// it, and every card and the question ran off the right edge. Dropdowns with free-length options give up their own width, and the
// page column never grows past the screen.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");
const FREE_LENGTH_DROPDOWNS = ["components/DriftAlert.tsx", "components/Results.tsx", "components/AnswerFeedback.tsx", "components/Turn.tsx"];

test("a dropdown with free-length options never sets the page's width", () => {
  for (const file of FREE_LENGTH_DROPDOWNS) {
    const tags = src(file).split("<select").slice(1).map((part) => /className="([^"]*)"/.exec(part)?.[1] ?? "");
    assert.ok(tags.length > 0, file);
    for (const classes of tags) assert.match(classes, /(^|\s)(w-full|max-w-\d+)(\s|$)/, `${file}: ${classes}`);
  }
});

test("the page column stays inside the screen", () => {
  for (const file of ["App.tsx", "components/NotebookView.tsx"]) {
    const column = src(file).match(/"mx-auto grid w-full max-w-3xl[^"]*gap-6[^"]*"/g) ?? [];
    assert.equal(column.length, 1, file);
    assert.match(column[0], /\bgrid-cols-1\b/, file);
  }
});
