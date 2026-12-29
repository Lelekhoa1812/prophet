import { test } from "node:test";
import assert from "node:assert/strict";
import { announcementFor, type AnnounceNow, type AnnounceSeen } from "../src/lib/announce.ts";
import { isCheckpoint } from "../src/lib/utils.ts";

const running: AnnounceSeen = { status: "running", answered: false, writing: false };
const now = (over: Partial<AnnounceNow>): AnnounceNow => ({
  status: "running", answered: false, writing: false, stoppedKept: null, ...over,
});

test("the first view of an answer announces nothing, so an old answer is quiet", () => {
  assert.equal(announcementFor(null, now({ status: "completed", answered: true }), isCheckpoint), null);
});

test("an unchanged answer announces nothing while it is still running", () => {
  assert.equal(announcementFor(running, now({}), isCheckpoint), null);
});

test("writing begins is announced once, on the change into it", () => {
  assert.deepEqual(announcementFor(running, now({ writing: true }), isCheckpoint), { text: "Writing the answer." });
  assert.equal(announcementFor({ ...running, writing: true }, now({ writing: true }), isCheckpoint), null);
});

test("an answer that finishes is announced as ready, with a desktop notification", () => {
  const said = announcementFor({ ...running, writing: true }, now({ status: "completed", answered: true }), isCheckpoint);
  assert.deepEqual(said, { text: "Prophet finished this question.", notify: "Answer ready" });
});

test("a question for the person is announced with a notification", () => {
  assert.deepEqual(announcementFor(running, now({ status: "waiting_user" }), isCheckpoint),
    { text: "Prophet needs your answer to continue.", notify: "Prophet needs your answer" });
});

test("a stop with a partial answer says so and that it was not checked", () => {
  const said = announcementFor({ ...running, writing: true }, now({ status: "cancelled", writing: true, stoppedKept: "draft" }), isCheckpoint);
  assert.equal(said?.text, "Stopped. The answer so far is below. It was not checked and may be incomplete.");
});

test("a stop after a checked answer says it was complete before the stop", () => {
  const said = announcementFor(running, now({ status: "cancelled", answered: true, stoppedKept: "complete" }), isCheckpoint);
  assert.equal(said?.text, "Stopped. The answer below was complete and checked before the stop.");
});

test("a stop with nothing kept says only that it stopped", () => {
  assert.equal(announcementFor(running, now({ status: "cancelled" }), isCheckpoint)?.text, "You stopped this question.");
});

test("a stopped answer that gains its text later is not announced as ready", () => {
  const cancelled: AnnounceSeen = { status: "cancelled", answered: false, writing: false };
  assert.equal(announcementFor(cancelled, now({ status: "cancelled", answered: true, stoppedKept: "draft" }), isCheckpoint), null);
});

test("a failure is announced once, with a notification", () => {
  assert.deepEqual(announcementFor(running, now({ status: "failed" }), isCheckpoint),
    { text: "Prophet stopped before this question finished.", notify: "Prophet couldn't finish" });
  assert.equal(announcementFor({ status: "failed", answered: false, writing: false }, now({ status: "failed" }), isCheckpoint), null);
});

test("a checkpoint is announced on the change into it", () => {
  assert.equal(announcementFor(running, now({ status: "checkpoint" }), isCheckpoint)?.text, "Paused at a checkpoint. Continue or answer now.");
});

test("a partial answer is announced as partial with its first reason, not as ready", () => {
  const headline = "Partial answer. The forecast used only 14 months of data.";
  const said = announcementFor({ ...running, writing: true }, now({ status: "partial", answered: true, partial: { text: headline } }), isCheckpoint);
  assert.deepEqual(said, { text: headline, notify: headline });
});

test("a partial answer is announced once, on the change into it", () => {
  const headline = "Partial answer. Prophet did not record why this answer is partial. Ask again with more detail.";
  const seen: AnnounceSeen = { status: "partial", answered: true, writing: false, partial: true };
  assert.equal(announcementFor(seen, now({ status: "partial", answered: true, partial: { text: headline } }), isCheckpoint), null);
});
