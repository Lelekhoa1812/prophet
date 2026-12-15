import { test } from "node:test";
import assert from "node:assert/strict";
import { api } from "../src/lib/api.ts";

// Captures the body the client sends to POST /api/missions, without a server.
async function bodyOf(call: () => Promise<unknown>): Promise<Record<string, unknown>> {
  const realFetch = globalThis.fetch;
  let sent: Record<string, unknown> = {};
  globalThis.fetch = (async (_url: unknown, init?: RequestInit) => {
    sent = JSON.parse(String(init?.body ?? "{}"));
    return new Response(JSON.stringify({ id: "m1" }), { status: 201, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  try {
    await call();
  } finally {
    globalThis.fetch = realFetch;
  }
  return sent;
}

test("a forecast with no tools turned off sends no denied_tools field", async () => {
  const body = await bodyOf(() => api.createMission("Forecast demand", [], undefined, false, []));
  assert.equal("denied_tools" in body, false);
  assert.equal(body.goal, "Forecast demand");
});

test("turned-off tools are sent as denied_tools", async () => {
  const body = await bodyOf(() => api.createMission("Forecast demand", [], "m", false, ["web_search", "web_fetch"]));
  assert.deepEqual(body.denied_tools, ["web_search", "web_fetch"]);
  assert.equal(body.model, "m");
});

test("plan first is sent only when it is on", async () => {
  const off = await bodyOf(() => api.createMission("Forecast demand", [], undefined, false, [], false));
  assert.equal("plan_first" in off, false);
  const on = await bodyOf(() => api.createMission("Forecast demand", [], undefined, false, [], true));
  assert.equal(on.plan_first, true);
});

test("approve actions is sent only when it is on", async () => {
  const off = await bodyOf(() => api.createMission("Forecast demand", [], undefined, false, [], false, false));
  assert.equal("approve_actions" in off, false);
  const on = await bodyOf(() => api.createMission("Forecast demand", [], undefined, false, [], false, true));
  assert.equal(on.approve_actions, true);
});
