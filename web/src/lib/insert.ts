// Put text in the question box of whatever is open (a quick forecast or a notebook), for the person to edit and send.
// The palette uses it for saved prompts; the open view listens and sets its draft. Nothing is sent.
export const INSERT_EVENT = "prophet:insert";

export function insertIntoComposer(text: string): void {
  window.dispatchEvent(new CustomEvent<string>(INSERT_EVENT, { detail: text }));
}

export function onInsert(handler: (text: string) => void): () => void {
  const listener = (e: Event) => handler((e as CustomEvent<string>).detail);
  window.addEventListener(INSERT_EVENT, listener);
  return () => window.removeEventListener(INSERT_EVENT, listener);
}

// The prompt with each {{placeholder}} replaced by its value (the server's fill_prompt, for the preview as it is typed).
export function fillPrompt(body: string, values: Record<string, string>): string {
  return body.replace(/\{\{\s*([A-Za-z][\w ]{0,30}?)\s*\}\}/g, (whole, name: string) => {
    const v = (values[name.split(/\s+/).join(" ")] ?? "").trim();
    return v || whole;
  });
}
