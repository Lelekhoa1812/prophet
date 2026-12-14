import { test } from "node:test";
import assert from "node:assert/strict";
import { TEXT_PREVIEW_LIMIT, clipNote, previewKind } from "../src/lib/artifactPreview.ts";

test("Markdown, CSV, TSV and text files get a preview, whatever their case", () => {
  assert.equal(previewKind("out/report.md"), "markdown");
  assert.equal(previewKind("out/Report.MARKDOWN"), "markdown");
  assert.equal(previewKind("out/forecast.csv"), "text");
  assert.equal(previewKind("out/table.tsv"), "text");
  assert.equal(previewKind("out/notes.txt"), "text");
});

test("images, spreadsheets, documents and names without an extension do not get a preview", () => {
  assert.equal(previewKind("out/chart.png"), "none");
  assert.equal(previewKind("out/chart.svg"), "none");
  assert.equal(previewKind("out/model.xlsx"), "none");
  assert.equal(previewKind("out/report.docx"), "none");
  assert.equal(previewKind("out/README"), "none");
  assert.equal(previewKind(".hidden"), "none");
});

test("a file within the limit is shown whole, with no note", () => {
  assert.equal(clipNote(TEXT_PREVIEW_LIMIT), null);
  assert.equal(clipNote(12), null);
});

test("a larger file says how much is shown and how big it is", () => {
  assert.equal(
    clipNote(3 * 1024 * 1024),
    "Showing the first 200 KB of 3072 KB. Download the file for the rest.",
  );
});
