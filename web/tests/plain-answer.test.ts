import assert from "node:assert/strict";
import { test } from "node:test";
import { plainAnswer } from "../src/lib/format.ts";

// Copy puts plain text beside the HTML: raw Markdown pasted "**" and "[[1]](https://...)" into mail and Teams.
test("an answer copies as plain text: no marks, citations as [n], links with their address", () => {
  const md =
    "## Copper\n\nOn 9 December 2026 copper settled at **$12,195.00** per tonne [[1]](https://www.westmetall.com/x).\n\n" +
    "1. [Market data](https://www.westmetall.com/en/markdaten.php), 2026-12-09\n\n_Figures are as published._ Use `fx`.";
  assert.equal(
    plainAnswer(md),
    "Copper\n\nOn 9 December 2026 copper settled at $12,195.00 per tonne [1].\n\n" +
      "1. Market data (https://www.westmetall.com/en/markdaten.php), 2026-12-09\n\nFigures are as published. Use fx.",
  );
});

test("a snake_case name and a lone asterisk are left alone", () => {
  assert.equal(plainAnswer("Model naive_drift scored 5 * 2 points."), "Model naive_drift scored 5 * 2 points.");
});
