import { test } from "node:test";
import assert from "node:assert/strict";
import { sharingSummary } from "../src/lib/sharingSummary.ts";

const available = [
  { name: "nim", label: "NVIDIA NIM", enabled: true, ready: true },
  { name: "openai", label: "OpenAI", enabled: true, ready: false },
];

test("the summary says paid search is on or off in plain words", () => {
  const on = sharingSummary({ web_research: true, paid_search: true, providers: null, available });
  assert.match(on, /paid search is on/);
  const off = sharingSummary({ web_research: true, paid_search: false, providers: null, available });
  assert.match(off, /paid search is off/);
});

test("a missing paid_search field counts as off, so an older API still reads correctly", () => {
  const s = sharingSummary({ web_research: false, providers: null, available } as never);
  assert.match(s, /paid search is off/);
});

test("the summary keeps the provider sentence", () => {
  const s = sharingSummary({ web_research: false, paid_search: false, providers: ["nim"], available });
  assert.equal(s, "web research is off; paid search is off; only NVIDIA NIM may receive its data.");
});
