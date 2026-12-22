// Whether the question may be sent while files are attached. A file still uploading or one that failed would be left
// out of the forecast without a word, so the send waits or the person removes or retries it. Pure, so it can be tested.
export type AttachmentStatus = { status: "uploading" | "ready" | "failed" };

export function attachmentSendBlock(items: AttachmentStatus[]): string | null {
  if (items.some((a) => a.status === "uploading")) return "Adding your files. You can ask once they are done.";
  const failed = items.filter((a) => a.status === "failed").length;
  if (failed === 0) return null;
  if (failed === 1) return "1 file didn't add. Remove it or try again before you send.";
  return `${failed} files didn't add. Remove them or try again before you send.`;
}
