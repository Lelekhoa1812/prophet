// An HTML file preview runs with no sandbox permissions, so a link in it would load another page inside the frame. Its links
// are switched off instead, and the note above the frame says so; the file can still be downloaded.
export function inertLinks(html: string): string {
  return html.replace(/<(a|area)\b([^>]*?)\shref\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, (_m, tag: string, rest: string) => `<${tag}${rest} data-link-off="true" aria-disabled="true"`);
}

export const INERT_LINKS_NOTE = "Links in this page are turned off in the preview. Download the file to open them.";
