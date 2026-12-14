import { test } from "node:test";
import assert from "node:assert/strict";
import { HTML_PREVIEW_LIMIT, TEXT_PREVIEW_LIMIT, clipNote, fileVersions, previewKind } from "../src/lib/artifactPreview.ts";

test("Markdown, CSV, TSV and text files get a preview, whatever their case", () => {
  assert.equal(previewKind("out/report.md"), "markdown");
  assert.equal(previewKind("out/Report.MARKDOWN"), "markdown");
  assert.equal(previewKind("out/forecast.csv"), "text");
  assert.equal(previewKind("out/table.tsv"), "text");
  assert.equal(previewKind("out/notes.txt"), "text");
});

test("an HTML file gets a preview as a static page", () => {
  assert.equal(previewKind("out/report.html"), "html");
  assert.equal(previewKind("out/Report.HTM"), "html");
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

test("a page up to the HTML limit is shown whole; a larger one says it is cut", () => {
  assert.equal(clipNote(HTML_PREVIEW_LIMIT, HTML_PREVIEW_LIMIT), null);
  assert.match(clipNote(3 * 1024 * 1024, HTML_PREVIEW_LIMIT) ?? "", /Showing the first 2048 KB/);
});

test("a file written by more than one run lists each copy, in run order", () => {
  const runs = [
    { run_id: "r1", files: [{ path: "out/notes.md", sha256: "a", bytes: 1 }, { path: "out/chart.png", sha256: "b", bytes: 2 }] },
    { run_id: "r2", files: [{ path: "out/notes.md", sha256: "c", bytes: 3 }] },
    { run_id: "r3", files: [{ path: "out/other.md", sha256: "d", bytes: 4 }] },
  ];
  const versions = fileVersions(runs, "out/notes.md");
  assert.deepEqual(versions.map((v) => v.runId), ["r1", "r2"]);
  assert.equal(versions[1].file.sha256, "c");
});

test("a file written by one run has one version, and an absent path has none", () => {
  const runs = [{ run_id: "r1", files: [{ path: "out/notes.md", sha256: "a", bytes: 1 }] }];
  assert.equal(fileVersions(runs, "out/notes.md").length, 1);
  assert.equal(fileVersions(runs, "out/missing.md").length, 0);
});
