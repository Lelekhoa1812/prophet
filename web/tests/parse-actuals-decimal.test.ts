import { test } from "node:test";
import assert from "node:assert/strict";
import { parseActuals } from "../src/lib/drift.ts";

test("hexadecimal, binary and octal forms are refused, not read as numbers", () => {
  for (const t of ["0x10", "0b101", "0o17"]) {
    const r = parseActuals(t, 12);
    assert.equal(r.ok, false, `${t} should be refused`);
  }
});

test("ordinary decimals, signs and exponents are still read", () => {
  assert.deepEqual(parseActuals("4.5\n-2\n1e3", 12), { ok: true, values: [4.5, -2, 1000] });
});
