import assert from "node:assert/strict";
import { test } from "node:test";
import { ApiError } from "../src/lib/api.ts";
import { isGone } from "../src/lib/format.ts";

// A deleted notebook or round answers 404 or 410; the pollers stop on it instead of asking every few seconds.
test("a 404 or 410 from the API means the thing is gone", () => {
  assert.equal(isGone(new ApiError("not found", 404)), true);
  assert.equal(isGone(new ApiError("gone", 410)), true);
});

test("other failures are retried", () => {
  assert.equal(isGone(new ApiError("busy", 503)), false);
  assert.equal(isGone(new Error("network down")), false);
  assert.equal(isGone(undefined), false);
});
