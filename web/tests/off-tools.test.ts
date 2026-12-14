import { test } from "node:test";
import assert from "node:assert/strict";
import { offToolsLabel, parseOffTools, toggleOffTool } from "../src/lib/offTools.ts";

test("a saved list is read back as sorted, unique tool names", () => {
  assert.deepEqual(parseOffTools('["web_fetch","sandbox_python","web_fetch"]'), ["sandbox_python", "web_fetch"]);
});

test("anything that is not a list of names is ignored", () => {
  assert.deepEqual(parseOffTools(null), []);
  assert.deepEqual(parseOffTools("not json"), []);
  assert.deepEqual(parseOffTools('{"web_fetch":true}'), []);
  assert.deepEqual(parseOffTools('["", 3, null, "ok"]'), ["ok"]);
});

test("toggling adds a name, and a second toggle takes it away", () => {
  const once = toggleOffTool([], "web_fetch");
  assert.deepEqual(once, ["web_fetch"]);
  assert.deepEqual(toggleOffTool(once, "web_fetch"), []);
  assert.deepEqual(toggleOffTool(["web_fetch"], "sandbox_python"), ["sandbox_python", "web_fetch"]);
});

test("the button says how many tools are off", () => {
  assert.equal(offToolsLabel(0), "Tools");
  assert.equal(offToolsLabel(2), "Tools off: 2");
});
