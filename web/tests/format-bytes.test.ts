import { test } from "node:test";
import assert from "node:assert/strict";
import { formatBytes } from "../src/lib/utils.ts";

test("a byte count reads in the largest unit that keeps it under 1024", () => {
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatBytes(1536), "1.5 KB");
  assert.equal(formatBytes(5 * 1024 * 1024), "5.00 MB");
  assert.equal(formatBytes(1024 ** 3), "1.00 GB");
  // The Settings data folder: 61,171,570,018 bytes was shown as "58337.76 MB" before the GB unit existed.
  assert.equal(formatBytes(61171570018), "56.97 GB");
});
