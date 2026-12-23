// An HTML file preview runs with no sandbox permissions, so a link in it would load another page inside the frame. Its links
// are switched off instead, and the note above the frame says so; the file can still be downloaded.
export function inertLinks(html: string): string {
  return html.replace(/<(a|area)\b([^>]*?)\shref\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, (_m, tag: string, rest: string) => `<${tag}${rest} data-link-off="true" aria-disabled="true"`);
}

export const INERT_LINKS_NOTE = "Links in this page are turned off in the preview. Download the file to open them.";

// The content policy the framed page runs under. It is written into the page itself, so it holds whatever the frame inherits.
// Nothing remote loads: pictures (including a CSS url()) are governed by img-src, fonts by font-src, stylesheets by style-src.
// Only inline styles and data or blob pictures are allowed. Scripts, forms, frames and connections are off.
const LOCAL_ONLY = [
  "default-src 'none'",
  "img-src data: blob:",
  "style-src 'unsafe-inline'",
  "font-src data:",
  "media-src data: blob:",
  "script-src 'none'",
  "connect-src 'none'",
  "frame-src 'none'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join("; ");

// After the person presses "Load pictures and fonts", the same policy with https pictures, styles and fonts allowed. Scripts,
// frames, connections and forms stay off.
const WITH_REMOTE = [
  "default-src 'none'",
  "img-src data: blob: https:",
  "style-src 'unsafe-inline' https:",
  "font-src data: https:",
  "media-src data: blob: https:",
  "script-src 'none'",
  "connect-src 'none'",
  "frame-src 'none'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join("; ");

// A meta refresh would move the frame to another address even in a sandbox, so it is removed, whatever the policy says.
function withoutRefresh(html: string): string {
  return html.replace(/<meta\b[^>]*http-equiv\s*=\s*["']?\s*refresh\b[^>]*>/gi, "");
}

// The page as it is framed: the policy first, then the page with its links and refreshes switched off. A doctype must stay the
// first thing in a page, or the browser draws it in quirks mode, so the policy goes after one.
export function previewDocument(html: string, options: { remote: boolean }): string {
  const meta = `<meta http-equiv="Content-Security-Policy" content="${options.remote ? WITH_REMOTE : LOCAL_ONLY}">`;
  const body = inertLinks(withoutRefresh(html));
  const doctype = /^\s*<!doctype[^>]*>/i.exec(body);
  if (doctype) return `${doctype[0]}${meta}${body.slice(doctype[0].length)}`;
  return `${meta}${body}`;
}
