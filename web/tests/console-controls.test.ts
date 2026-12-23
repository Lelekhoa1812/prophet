import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("no component uses the browser's own confirm box; the console's dialog is used instead", () => {
  for (const file of readdirSync(new URL("../src/components/", import.meta.url))) {
    if (!file.endsWith(".tsx")) continue;
    assert.doesNotMatch(src(`components/${file}`), /window\.confirm\(|(?<![.\w])confirm\(/, `${file} uses confirm()`);
  }
});

test("Show more keeps its place: it is aria-disabled, not removed or disabled, once the last page is in", () => {
  const sidebar = src("components/Sidebar.tsx");
  assert.match(sidebar, /All \$\{what\} shown/);
  assert.match(sidebar, /aria-disabled=\{inert\}/);
  assert.doesNotMatch(sidebar, /disabled=\{loadingMore\}/);
});
