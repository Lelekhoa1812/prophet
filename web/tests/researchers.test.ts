import { test } from "node:test";
import assert from "node:assert/strict";
import { researchersOf } from "../src/lib/researchers.ts";

const started = (agent_id: string, name: string, task: string) => ({ kind: "agent.started", payload: { agent_id, name, task } });

test("each researcher the run started gets one line, in the order they started", () => {
  const events = [
    { kind: "mission.started", payload: {} },
    started("a1", "Rates", "Find the current cash rate and the next meeting date."),
    started("a2", "Migration", "Find the latest net overseas migration figures."),
  ];
  assert.deepEqual(researchersOf(events), [
    { id: "a1", name: "Rates", task: "Find the current cash rate and the next meeting date." },
    { id: "a2", name: "Migration", task: "Find the latest net overseas migration figures." },
  ]);
});

test("a researcher that appears twice in the events is listed once", () => {
  assert.equal(researchersOf([started("a1", "Rates", "x"), started("a1", "Rates", "x")]).length, 1);
});

test("a researcher with no name or brief still gets a line that says what it is", () => {
  assert.deepEqual(researchersOf([{ kind: "agent.started", payload: { agent_id: "a9" } }]), [{ id: "a9", name: "Researcher", task: "No brief recorded." }]);
});

test("a long brief is cut so one line stays one line", () => {
  const task = "word ".repeat(80);
  const [r] = researchersOf([started("a1", "Rates", task)]);
  assert.ok(r.task.length <= 141 && r.task.endsWith("…"));
});

test("events that are not researchers give none", () => {
  assert.deepEqual(researchersOf([{ kind: "feedback", payload: {} }]), []);
});
