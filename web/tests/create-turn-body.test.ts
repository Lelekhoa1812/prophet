import { test } from "node:test";
import assert from "node:assert/strict";
import { api } from "../src/lib/api.ts";

async function bodyOf(call: () => Promise<unknown>): Promise<Record<string, unknown>> {
  const realFetch = globalThis.fetch;
  let sent: Record<string, unknown> = {};
  globalThis.fetch = (async (_url: unknown, init?: RequestInit) => {
    sent = JSON.parse(String(init?.body ?? "{}"));
    return new Response(JSON.stringify({ id: "t1", seq: 1 }), { status: 201, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  try {
    await call();
  } finally {
    globalThis.fetch = realFetch;
  }
  return sent;
}

test("a notebook turn sends approve_actions only when it is on", async () => {
  const off = await bodyOf(() => api.createTurn("nb1", "Save a table of the totals"));
  assert.equal("approve_actions" in off, false);
  const on = await bodyOf(() => api.createTurn("nb1", "Save a table of the totals", undefined, true));
  assert.equal(on.approve_actions, true);
});

test("a notebook turn sends plan_first only when it is on", async () => {
  const off = await bodyOf(() => api.createTurn("nb1", "Forecast the cash rate"));
  assert.equal("plan_first" in off, false);
  const on = await bodyOf(() => api.createTurn("nb1", "Forecast the cash rate", undefined, false, true));
  assert.equal(on.plan_first, true);
});
