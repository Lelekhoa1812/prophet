import assert from "node:assert/strict";
import test from "node:test";
import { docFromGoal, goalFromDoc, plainFromDoc } from "../src/lib/mentions.ts";
import { composerSubmission, sideTask } from "../src/lib/commands.ts";

test("new command metadata controls chip text while the stable id is stored", () => {
  const doc = docFromGoal("Use this playbook.");
  doc.content[0].content = [
    { type: "commandMention", attrs: { kind: "skill", id: "choose-model-by-backtest", label: "Choose model by backtest", command: "choose_model" } },
  ];
  assert.equal(plainFromDoc(doc), "/choose_model");
  assert.equal(goalFromDoc(doc), "[/choose_model](prophet:skill/choose-model-by-backtest)");
});

test("legacy links preserve their original readable label and id", () => {
  const legacy = "[/Choose model by backtest](prophet:skill/choose-model-by-backtest)";
  const doc = docFromGoal(legacy);
  assert.equal(plainFromDoc(doc), "/Choose model by backtest");
  assert.equal(goalFromDoc(doc), legacy);
});

test("a side command can send alongside a working task while ordinary sends stay blocked", () => {
  assert.deepEqual(composerSubmission("/btw Check the source", false, true, true, true), { side: true, canSend: true });
  assert.deepEqual(composerSubmission("Change the main task", false, true, true, true), { side: false, canSend: false });
  assert.equal(composerSubmission("/btw", false, true, true, true).canSend, false);
  assert.equal(composerSubmission("/btw Check", true, true, true, true).canSend, false);
  assert.equal(composerSubmission("/btw Check", false, true, true, false).canSend, false);
  assert.equal(sideTask("Ask about /btw in prose"), null);
  assert.equal(sideTask("/btw [/handover](prophet:skill/deliverables-and-handover)"), "[/handover](prophet:skill/deliverables-and-handover)");
});
