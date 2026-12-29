// The links the message renderer will open: web and mail addresses, in-page anchors and same-site paths. A protocol-relative
// link ("//host") leaves this site, and so does "/\host" (browsers read the backslash as a slash), so neither is allowed.
const SAFE_URL = /^(https?:|mailto:|#|\/(?![\/\\]))/i;

export function isSafeUrl(url: string): boolean {
  return SAFE_URL.test(url);
}
