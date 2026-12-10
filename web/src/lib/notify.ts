// Telling a person who switched tabs that Prophet finished or needs them. Runs take minutes, so people leave the tab.
// The tab title gains a dot until the tab is seen again; a desktop notification is shown only when the person allowed
// notifications (asked once, when they send their first question, which is a user gesture the browser requires).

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
    if (typeof Notification !== "undefined" && Notification.permission === "default") void Notification.requestPermission();
  } catch {
    /* some browsers throw outside a gesture; the title dot still works */
  }
}

export function notifyDone(title: string, body: string): void {
  if (typeof document === "undefined" || !document.hidden) return;
  pending += 1;
  document.title = `(${pending}) ${BASE_TITLE}`;
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "granted") {
      const n = new Notification(title, { body: body.slice(0, 180), tag: "prophet-run" });
      n.onclick = () => {
        window.focus();
        n.close();
      };
    }
  } catch {
    /* notifications unavailable (for example, an insecure origin): the title dot is enough */
  }
}
