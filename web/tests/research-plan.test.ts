import assert from "node:assert/strict";
import { test } from "node:test";
import { handedOut, handOverTitle, planSummary, researchPlanOf, workingLine } from "../src/lib/handOver.ts";

const plan = {
  question_type: "forecast",
  decision: "Whether to buy now or wait",
  factors: [
    { name: "Interest rates", lens: "economic", order: "direct", mechanism: "Dearer loans cut budgets", look_for: "RBA path" },
    { name: "Migration", lens: "social", order: "second_order", mechanism: "More households", look_for: "ABS arrivals" },
    { name: "" },
  ],
  set_aside: [{ name: "Weather", why: "No effect in a year" }],
};

test("several researchers sent at once are counted, whichever field the lead used", () => {
  assert.deepEqual(handedOut({ action: "lanes", lanes: [{ task: "a", name: "Rates" }, { task: "b" }] }), ["Rates", "b"]);
  assert.deepEqual(handedOut({ action: "delegate", tasks: [{ task: "a" }] }), ["a"]);
  assert.deepEqual(handedOut({ action: "delegate", task: "find the budget paper" }), ["find the budget paper"]);
  assert.deepEqual(handedOut({ action: "delegate", tasks: [{}, null] }), []);
});

test("the step names what was handed out and never has an empty title", () => {
  assert.equal(handOverTitle({ action: "lanes", lanes: [{ task: "a" }, { task: "b" }, { task: "c" }] }), "Sent out 3 researchers");
  assert.equal(handOverTitle({ action: "delegate", task: "a" }), "Asked a specialist");
  assert.equal(handOverTitle({ action: "lanes" }), "Asked a specialist");
});

test("the status line says researchers are working, not that the run is wrapping up", () => {
  assert.equal(workingLine({ action: "lanes", lanes: [{ task: "a" }, { task: "b" }] }), "2 researchers are working on separate parts");
  assert.equal(workingLine({ action: "delegate", task: "a" }), "A specialist is working on one part");
});

test("the stored research plan is read from its step, without unnamed factors", () => {
  const read = researchPlanOf([{ name: "plan:d0:0", output: {} }, { name: "research_plan", output: plan }]);
  assert.equal(read?.factors.length, 2);
  assert.equal(read?.set_aside[0].name, "Weather");
  assert.equal(planSummary(read!), "Research plan: 2 factors, 1 set aside");
  assert.equal(planSummary({ ...read!, factors: read!.factors.slice(0, 1), set_aside: [] }), "Research plan: 1 factor");
});

test("a mission without a usable plan shows none", () => {
  assert.equal(researchPlanOf([]), null);
  assert.equal(researchPlanOf([{ name: "research_plan", output: {} }]), null);
  assert.equal(researchPlanOf([{ name: "research_plan", output: { factors: [] } }]), null);
  assert.equal(researchPlanOf([{ name: "research_plan", output: null }]), null);
});
