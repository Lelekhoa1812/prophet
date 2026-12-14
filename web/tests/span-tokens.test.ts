import assert from "node:assert/strict";
import { test } from "node:test";
import { linkSpans, spanFromHref, spanLabel } from "../src/lib/spanTokens.ts";

const P = "a1b2c3d4e5f6:120-480";
const T = "a1b2c3d4e5f6:table[2]:0-9";

test("a passage span becomes a span link with a readable label", () => {
  assert.equal(linkSpans(`the rate was held (${P}).`), `the rate was held ([passage 120–480](#span:${P})).`);
});

test("a table span becomes a span link labelled with its table number", () => {
  assert.equal(linkSpans(`see ${T}`), `see [table 2](#span:${T})`);
});

test("spans inside code are left as they are", () => {
  const inline = "use `a1b2c3d4e5f6:1-2` here";
  assert.equal(linkSpans(inline), inline);
  const fenced = "```\n" + P + "\n```";
  assert.equal(linkSpans(fenced), fenced);
});

test("a span that is already a link target is left alone", () => {
  const linked = `[the page](https://example.org/${P})`;
  assert.equal(linkSpans(linked), linked);
});

test("a longer number is not read as a span", () => {
  assert.equal(linkSpans("a1b2c3d4e5f6:1-2345678x"), "a1b2c3d4e5f6:1-2345678x");
});

test("a span href is read back to its token, and any other link is not", () => {
  assert.equal(spanFromHref(`#span:${P}`), P);
  assert.equal(spanFromHref(`#span:${T}`), T);
  assert.equal(spanFromHref("#span:nothex:1-2"), null);
  assert.equal(spanFromHref("https://example.org"), null);
  assert.equal(spanFromHref("#section"), null);
});

test("a table span href the sanitiser has percent-encoded is still read", () => {
  assert.equal(spanFromHref(`#span:${encodeURIComponent(T)}`), T);
  assert.equal(spanFromHref("#span:%E0%A4%A"), null);
});

test("a landed-file span is labelled with its row count", () => {
  assert.equal(spanLabel("a1b2c3d4e5f6:data:0-9"), "data, 9 rows");
  assert.equal(linkSpans("a1b2c3d4e5f6:data:0-9"), "[data, 9 rows](#span:a1b2c3d4e5f6:data:0-9)");
});

test("a row span is labelled with its row number", () => {
  assert.equal(spanLabel("a1b2c3d4e5f6:row[3]"), "row 3");
  assert.equal(linkSpans("see a1b2c3d4e5f6:row[3]"), "see [row 3](#span:a1b2c3d4e5f6:row[3])");
});

test("labels for both kinds", () => {
  assert.equal(spanLabel(P), "passage 120–480");
  assert.equal(spanLabel(T), "table 2");
});
