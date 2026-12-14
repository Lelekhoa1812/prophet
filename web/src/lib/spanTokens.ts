// Citation spans (roadmap item 8) as the research tools print them: "<12 hex>:<start>-<end>" for a passage and
// "<12 hex>:table[n]:0-<rows>" for a table. In an answer, a span becomes a chip that reads the stored passage. Code is left
// alone, and a span that is already part of a link is left alone too.

const TOKEN = "[0-9a-f]{12}:(?:\\d+-\\d+|table\\[\\d+\\]:0-\\d+|data:0-\\d+|row\\[\\d+\\])";
export const SPAN_TOKEN = new RegExp(`(?<![0-9A-Za-z])${TOKEN}(?![0-9A-Za-z])`, "g");
const WHOLE = new RegExp(`^${TOKEN}$`);
const FRAGMENT = "#span:";

// A label a reader can scan: "passage 120–480" or "table 2".
export function spanLabel(token: string): string {
  const table = /^[0-9a-f]{12}:table\[(\d+)\]/.exec(token);
  if (table) return `table ${table[1]}`;
  const data = /:data:0-(\d+)$/.exec(token);
  if (data) return `data, ${data[1]} rows`;
  const row = /:row\[(\d+)\]$/.exec(token);
  if (row) return `row ${row[1]}`;
  const passage = /:(\d+)-(\d+)$/.exec(token);
  return passage ? `passage ${passage[1]}–${passage[2]}` : token;
}

// Each span in the text outside code and outside existing links becomes a fragment link the renderer turns into a chip.
export function linkSpans(text: string): string {
  return text
    .split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`|\[[^\]\n]*\]\([^)\n]*\))/)
    .map((part, i) => (i % 2 ? part : part.replace(SPAN_TOKEN, (token) => `[${spanLabel(token)}](${FRAGMENT}${token})`)))
    .join("");
}

// The span a link's href names, or null for any other link.
export function spanFromHref(href: string): string | null {
  if (!href.startsWith(FRAGMENT)) return null;
  // The sanitiser percent-encodes the brackets of a table span ("table%5B2%5D"), so the href is decoded first.
  let token: string;
  try {
    token = decodeURIComponent(href.slice(FRAGMENT.length));
  } catch {
    return null;
  }
  return WHOLE.test(token) ? token : null;
}
