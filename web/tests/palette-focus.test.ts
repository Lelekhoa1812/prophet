import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// The search box of the command palette is a combobox input. Its focus must be visible: the input's class names a focus-visible
// outline in ember, and it does not remove the outline without putting another one in its place.
const source = readFileSync(new URL("../src/components/CommandPalette.tsx", import.meta.url), "utf8");
const input = /<input[\s\S]*?role="combobox"[\s\S]*?className="([^"]*)"/.exec(source);

test("the palette's search box has a visible focus outline", () => {
  assert.ok(input, "the combobox input was not found");
  const classes = input[1].split(/\s+/);
  assert.ok(classes.includes("focus-visible:outline-2"), "no focus-visible outline width");
  assert.ok(classes.includes("focus-visible:outline-ember"), "no ember focus-visible outline colour");
  if (classes.includes("focus:outline-none")) assert.ok(classes.some((c) => c.startsWith("focus-visible:outline")));
});
