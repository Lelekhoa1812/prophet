import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const src = (file: string) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

test("a quick forecast keeps Stop while it waits for an answer", () => {
  const app = src("App.tsx");
  assert.match(app, /waiting_user/);
  assert.match(app, /working=\{current !== null && \(isWorking\(current\.status\) \|\| current\.status === "waiting_user"\)\}/);
});
