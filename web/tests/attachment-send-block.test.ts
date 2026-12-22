import assert from "node:assert/strict";
import { test } from "node:test";
import { attachmentSendBlock } from "../src/lib/attachments.ts";

// A file that has not reached the server is not sent with the question, so the send waits or the person decides.
test("nothing blocks the send when every file is ready or there are none", () => {
  assert.equal(attachmentSendBlock([]), null);
  assert.equal(attachmentSendBlock([{ status: "ready" }, { status: "ready" }]), null);
});

test("a file still uploading blocks the send", () => {
  assert.equal(attachmentSendBlock([{ status: "ready" }, { status: "uploading" }]), "Adding your files. You can ask once they are done.");
});

test("a failed file blocks the send and offers remove or retry", () => {
  assert.equal(attachmentSendBlock([{ status: "failed" }]), "1 file didn't add. Remove it or try again before you send.");
  assert.equal(attachmentSendBlock([{ status: "ready" }, { status: "failed" }, { status: "failed" }]), "2 files didn't add. Remove them or try again before you send.");
});

test("an upload still running is reported before a failed one", () => {
  assert.equal(attachmentSendBlock([{ status: "failed" }, { status: "uploading" }]), "Adding your files. You can ask once they are done.");
});
