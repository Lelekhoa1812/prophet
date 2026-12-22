import assert from "node:assert/strict";
import { test } from "node:test";
import { readFrom, removeFrom, writeTo } from "../src/lib/storage.ts";

// Browsers can refuse storage (privacy modes, blocked cookies) or fill it. Reading or writing must then not throw.
const denied = () => {
  throw new DOMException("denied", "SecurityError");
};
const memory = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
};

test("a refused store reads as nothing instead of throwing", () => {
  assert.equal(readFrom(denied, "prophet.quickAnswer"), null);
  assert.equal(readFrom(() => null, "prophet.quickAnswer"), null);
});

test("a stored value is read back", () => {
  const store = memory();
  store.setItem("prophet.planFirst", "1");
  assert.equal(readFrom(() => store, "prophet.planFirst"), "1");
});

test("a refused or full store is skipped on write and reports false", () => {
  assert.equal(writeTo(denied, "k", "v"), false);
  assert.equal(writeTo(() => ({ ...memory(), setItem: () => { throw new DOMException("full", "QuotaExceededError"); } }), "k", "v"), false);
  assert.doesNotThrow(() => removeFrom(denied, "k"));
});

test("a write to a working store reports true", () => {
  assert.equal(writeTo(() => memory(), "k", "v"), true);
});
