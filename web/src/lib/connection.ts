// What the person hears and sees when the browser loses or regains its connection. Pure, so it can be tested.
// The offline state in the chat states spec: say so before a send fails, say that the draft is kept, and announce the return.
export type ConnectionNotice = { tone: "offline" | "restored"; text: string };

export const OFFLINE_TEXT =
  "You're offline. Prophet can't send or update until you reconnect. Unsent text stays in this browser.";
export const RESTORED_TEXT = "Back online.";

// `wasOnline` is the state the last check saw; `online` is the new state. A repeat of the same state is quiet, so a
// second "offline" event does not announce again. A page that loads while offline starts with wasOnline = true.
export function connectionNotice(wasOnline: boolean, online: boolean): ConnectionNotice | null {
  if (!online) return wasOnline ? { tone: "offline", text: OFFLINE_TEXT } : null;
  return wasOnline ? null : { tone: "restored", text: RESTORED_TEXT };
}

// Whether Prophet can be reached. The browser's own flag is only a hint: it can say offline while the server, which usually runs
// on this computer, answers. So a "no" from the browser is checked with the server before anything is blocked.
export async function reachable(browserOnline: boolean, askServer: () => Promise<unknown>): Promise<boolean> {
  if (browserOnline) return true;
  try {
    await askServer();
    return true;
  } catch {
    return false;
  }
}

// While the browser says it is offline, the server is asked again this often.
export const RECHECK_MS = 5000;

// How long the "Back online." line stays before it clears. The offline line stays until the connection returns.
export const RESTORED_HOLD_MS = 4000;

// The reason Send is blocked while the browser is offline, or null. The draft stays in the box, so the reason says so.
export function sendBlockReason(online: boolean): string | null {
  return online ? null : "You're offline. Your message is kept here until you reconnect.";
}
