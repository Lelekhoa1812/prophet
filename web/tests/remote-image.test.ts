import { test } from "node:test";
import assert from "node:assert/strict";
import { imageSource } from "../src/lib/remoteImage.ts";

test("an artefact image on this console's own API loads at once", () => {
  assert.deepEqual(imageSource("/api/missions/m1/files/chart.png"), { kind: "local", src: "/api/missions/m1/files/chart.png" });
});

test("a data: or blob: image loads at once", () => {
  assert.equal(imageSource("data:image/png;base64,AAAA").kind, "data");
  assert.equal(imageSource("blob:http://127.0.0.1:5173/abc").kind, "local");
});

test("a web address waits for the person to load it", () => {
  const r = imageSource("https://tracker.example.com/pixel.gif?x=1");
  assert.equal(r.kind, "remote");
  assert.equal(r.host, "tracker.example.com");
});

test("a protocol-relative address is remote, not this site", () => {
  assert.equal(imageSource("//tracker.example.com/p.gif").kind, "remote");
});

test("a script or other scheme is not loaded at all", () => {
  assert.equal(imageSource("javascript:alert(1)").kind, "none");
  assert.equal(imageSource("file:///etc/passwd").kind, "none");
  assert.equal(imageSource("").kind, "none");
});
