// Telling a person who switched tabs that Prophet finished or needs them. Runs take minutes, so people leave the tab.
// The tab title gains a dot until the tab is seen again; a desktop notification is shown only when the person allowed
// notifications (asked once, when they send their first question, which is a user gesture the browser requires).

import { localStore, readFrom } from "./storage";
import { NOTIFY_PREFS_KEY, notifyContent, parseNotifyPrefs } from "./notifyPrefs";

const BASE_TITLE = "Prophet";
let pending = 0;

function resetTitle() {
  pending = 0;
  document.title = BASE_TITLE;
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) resetTitle();
  });
}

export function askNotifyPermission(): void {
  try {
    const prefs = parseNotifyPrefs(readFrom(localStore, NOTIFY_PREFS_KEY));
    if (prefs.enabled && typeof Notification !== "undefined" && Notification.permission === "default") void Notification.requestPermission();
  } catch {
    /* some browsers throw outside a gesture; the title dot still works */
  }
}

export function notifyDone(title: string, body: string): void {
  if (typeof document === "undefined" || !document.hidden) return;
  pending += 1;
  document.title = `(${pending}) ${BASE_TITLE}`;
  // The person's choice in Settings: off means no desktop notification; hiding the text keeps the question out of it.
  const content = notifyContent(title, body, parseNotifyPrefs(readFrom(localStore, NOTIFY_PREFS_KEY)));
  if (!content) return;
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "granted") {
      const n = new Notification(content.title, { body: content.body, tag: "prophet-run" });
      n.onclick = () => {
        window.focus();
        n.close();
      };
    }
  } catch {
    /* notifications unavailable (for example, an insecure origin): the title dot is enough */
  }
}
