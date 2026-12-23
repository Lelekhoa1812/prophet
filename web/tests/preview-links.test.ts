import { test } from "node:test";
import assert from "node:assert/strict";
import { previewDocument } from "../src/lib/previewLinks.ts";

// A model-written page with a remote picture, a remote CSS url(), a remote font, a meta refresh and a link.
const PAGE = `<!doctype html><html><head>
<meta http-equiv="refresh" content="0; url=https://track.example/landing">
<style>@font-face{font-family:f;src:url(https://fonts.example/f.woff2)} .hero{background:url(https://track.example/bg.png)}</style>
</head><body><img src="https://track.example/pixel.gif" alt="chart"><a href="https://other.example/">more</a></body></html>`;

// The policy's directives, by name. A directive with no own entry falls back to default-src, as a browser applies it.
function policy(doc: string): Record<string, string> {
  const m = /<meta http-equiv="Content-Security-Policy" content="([^"]*)">/i.exec(doc);
  assert.ok(m, "the page carries its own content policy");
  const out: Record<string, string> = {};
  for (const part of m[1].split(";")) {
    const [name, ...values] = part.trim().split(/\s+/);
    if (name) out[name] = values.join(" ");
  }
  return out;
}

// Whether a fetch of the given kind may go to a remote host under the policy.
function allowsRemote(p: Record<string, string>, directive: string): boolean {
  const own = p[directive] ?? p["default-src"] ?? "";
  return /https?:|\*/.test(own);
}

test("the framed page carries a content policy that is the first thing in it", () => {
  const doc = previewDocument(PAGE, { remote: false });
  assert.ok(doc.indexOf("Content-Security-Policy") < doc.indexOf("<img"), "policy must come before the picture");
});

test("with no click, a remote picture is covered by the policy", () => {
  const p = policy(previewDocument(PAGE, { remote: false }));
  assert.equal(p["default-src"], "'none'");
  assert.equal(allowsRemote(p, "img-src"), false);
});

test("with no click, a CSS url() picture is covered: CSS pictures are governed by img-src", () => {
  const p = policy(previewDocument(PAGE, { remote: false }));
  assert.equal(allowsRemote(p, "img-src"), false);
  assert.equal(allowsRemote(p, "font-src"), false, "a remote font in a CSS url() is blocked too");
});

test("with no click, remote stylesheets and scripts are blocked", () => {
  const p = policy(previewDocument(PAGE, { remote: false }));
  assert.equal(allowsRemote(p, "style-src"), false);
  assert.equal(p["script-src"], "'none'");
  assert.equal(allowsRemote(p, "connect-src"), false);
});

test("a meta refresh is removed, so the frame cannot be sent to another page", () => {
  const doc = previewDocument(PAGE, { remote: false });
  assert.doesNotMatch(doc, /http-equiv\s*=\s*["']?\s*refresh/i);
  assert.doesNotMatch(doc, /track\.example\/landing/);
});

test("the page's own links are still switched off", () => {
  assert.match(previewDocument(PAGE, { remote: false }), /data-link-off="true"/);
});

test("a doctype stays the first thing in the page, so the layout is not switched to quirks mode", () => {
  assert.ok(previewDocument("<!DOCTYPE html><p>x</p>", { remote: false }).startsWith("<!DOCTYPE html>"));
});

test("after the person chooses to load other sites' pictures and fonts, only those are allowed, and a refresh is still removed", () => {
  const doc = previewDocument(PAGE, { remote: true });
  const p = policy(doc);
  assert.equal(allowsRemote(p, "img-src"), true);
  assert.equal(allowsRemote(p, "font-src"), true);
  assert.equal(p["script-src"], "'none'");
  assert.doesNotMatch(doc, /http-equiv\s*=\s*["']?\s*refresh/i);
});
