// Desktop notifications: on or off, and whether the text of a question or answer is shown in them. The tab-title dot is
// separate and always works. Stored per browser.
export type NotifyPrefs = { enabled: boolean; showText: boolean };
export const NOTIFY_PREFS_KEY = "prophet.notifyPrefs";
const DEFAULTS: NotifyPrefs = { enabled: true, showText: true };

export function parseNotifyPrefs(raw: string | null): NotifyPrefs {
  if (!raw) return { ...DEFAULTS };
  try {
    const v = JSON.parse(raw) as Partial<NotifyPrefs>;
    return {
      enabled: typeof v.enabled === "boolean" ? v.enabled : DEFAULTS.enabled,
      showText: typeof v.showText === "boolean" ? v.showText : DEFAULTS.showText,
    };
  } catch {
    return { ...DEFAULTS };
  }
}

export function serializeNotifyPrefs(p: NotifyPrefs): string {
  return JSON.stringify({ enabled: p.enabled, showText: p.showText });
}

// The desktop notification to show, or null when none should be shown. With the text hidden, the body is a plain pointer.
export function notifyContent(title: string, body: string, p: NotifyPrefs): { title: string; body: string } | null {
  if (!p.enabled) return null;
  if (!p.showText) return { title, body: "Open Prophet to read it." };
  return { title, body: body.slice(0, 180) };
}
