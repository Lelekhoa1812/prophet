import assert from "node:assert/strict";
import { test } from "node:test";
import { workingBlockReason } from "../src/lib/queueBlock.ts";

// While Prophet works, one question can be queued. A second one is not taken, and the person is told why.
test("with nothing queued, the reason says Enter queues the question", () => {
  assert.match(workingBlockReason(false), /Press Enter to queue your next question/);
});

test("with a question already queued, the reason says so and does not offer a second queue", () => {
  const reason = workingBlockReason(true);
  assert.match(reason, /already queued/);
  assert.match(reason, /Remove it/);
  assert.doesNotMatch(reason, /Press Enter to queue/);
});
