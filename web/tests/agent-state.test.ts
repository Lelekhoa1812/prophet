import { test } from "node:test";
import assert from "node:assert/strict";
import { AGENT_STATE, stateOf } from "../src/lib/agentState.ts";
import { statusInfo } from "../src/lib/utils.ts";

// Every status a sub-agent session can reach: open (store.OPEN_AGENT), a lane's own result (goal.py lane reports),
// and what store.AGENT_CLOSE copies from the mission when it ends.
const REACHABLE = ["created", "running", "started", "met", "partial", "not_met", "budget", "failed", "stalled",
  "cancelled", "outcome_unknown", "checkpoint", "done", "completed", "superseded", "waiting_user"];

test("every status a sub-agent can reach has its own plain label, not the raw key", () => {
  for (const s of REACHABLE) {
    assert.ok(AGENT_STATE[s], `no label for sub-agent status '${s}'`);
  }
});

test("a lane that ran out of its allowance does not read as the raw word 'Budget'", () => {
  assert.notEqual(stateOf("budget").label, "Budget");
});

test("a sub-agent closed as outcome_unknown reads the same as its mission", () => {
  assert.equal(stateOf("outcome_unknown").label, statusInfo("outcome_unknown").label);
  assert.equal(stateOf("outcome_unknown").tone, "bad");
});

test("an unknown status still falls back to readable words", () => {
  assert.equal(stateOf("some_new_state").label, "Some new state");
});
