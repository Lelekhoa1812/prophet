import { test } from "node:test";
import assert from "node:assert/strict";
import { driftPanelMode } from "../src/lib/drift.ts";

// The drift card is hidden only when the mission holds no stored forecast at all. When forecasts exist but none can be
// checked, the card stays with the reason, so the reader is not left with silence and no explanation.
test("no stored forecasts hides the drift card", () => {
  assert.equal(driftPanelMode([]), "hidden");
});

test("forecasts that can all be checked show the check", () => {
  assert.equal(driftPanelMode([{ checkable: true }, { checkable: true }]), "check");
});

test("forecasts that exist but none can be checked show the reason, not silence", () => {
  assert.equal(driftPanelMode([{ checkable: false }, { checkable: false }]), "unchecked_only");
});

test("a mix shows the check, with the unchecked reasons beneath it", () => {
  assert.equal(driftPanelMode([{ checkable: false }, { checkable: true }]), "check");
});
