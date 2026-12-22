import assert from "node:assert/strict";
import { test } from "node:test";
import { ROOT_FALLBACK, rootErrorDetail } from "../src/lib/rootError.ts";

// If the whole console fails to render, the person sees a short plain message, and the detail goes to the console.
test("the fallback is short plain text with a way forward", () => {
  assert.match(ROOT_FALLBACK.heading, /couldn't open/);
  assert.match(ROOT_FALLBACK.action, /Reload/);
});

test("the detail is the error message, or the text of anything else thrown", () => {
  assert.equal(rootErrorDetail(new Error("storage blocked")), "storage blocked");
  assert.equal(rootErrorDetail("plain"), "plain");
});
