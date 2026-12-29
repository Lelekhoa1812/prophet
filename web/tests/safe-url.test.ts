import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { isSafeUrl } from "../src/lib/safeUrl.ts";

test("links to web, mail, in-page and same-site paths are allowed", () => {
  assert.equal(isSafeUrl("https://example.com/a"), true);
  assert.equal(isSafeUrl("http://example.com"), true);
  assert.equal(isSafeUrl("mailto:someone@example.com"), true);
  assert.equal(isSafeUrl("#sources"), true);
  assert.equal(isSafeUrl("/artifacts/run-1/forecast.csv"), true);
});

// A protocol-relative link ("//host") leaves this site, so it is rejected like any other outside link. A backslash
// ("/\host") is read by browsers as "//host", so it is rejected too.
test("protocol-relative links to another host are rejected", () => {
  assert.equal(isSafeUrl("//evil.example/x"), false);
  assert.equal(isSafeUrl("/\\evil.example/x"), false);
  assert.equal(isSafeUrl("javascript:alert(1)"), false);
});

test("the markdown link renderer uses the shared check", () => {
  const md = readFileSync(new URL("../src/components/Markdown.tsx", import.meta.url), "utf8");
  assert.match(md, /isSafeUrl\(url\)/);
  assert.doesNotMatch(md, /const SAFE_URL/);
});
