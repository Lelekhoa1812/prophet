import { test } from "node:test";
import assert from "node:assert/strict";
import { appendPage, nextOffsetOf, pagePath } from "../src/lib/paging.ts";

test("a paged body names the next offset", () => {
  assert.equal(nextOffsetOf({ items: [1, 2], next_offset: 2 }, null), 2);
  assert.equal(nextOffsetOf({ items: [1], next_offset: null }, null), null);
});

test("a bare list takes the next offset from the X-Next-Offset header", () => {
  const h = new Headers({ "X-Next-Offset": "50" });
  assert.equal(nextOffsetOf([1, 2, 3], h), 50);
});

test("a bare list with no header, from an API that does not page, has no next page", () => {
  assert.equal(nextOffsetOf([1, 2, 3], new Headers()), null);
  assert.equal(nextOffsetOf([1, 2, 3], null), null);
});

test("an unpaged object body with no next field has no next page", () => {
  assert.equal(nextOffsetOf({ items: [1] }, null), null);
});

test("a path gets limit and offset, and keeps its own query", () => {
  assert.equal(pagePath("/api/notebooks", { limit: 50, offset: 0 }), "/api/notebooks?limit=50&offset=0");
  assert.equal(pagePath("/api/notebooks/a?since=v1", { limit: 20, offset: 40 }), "/api/notebooks/a?since=v1&limit=20&offset=40");
});

test("appending a page keeps rows in order and drops a repeated id", () => {
  const shown = [{ id: "a" }, { id: "b" }];
  const more = [{ id: "b" }, { id: "c" }];
  assert.deepEqual(appendPage(shown, more, (r) => r.id).map((r) => r.id), ["a", "b", "c"]);
});
