import { useId, useState } from "react";
import { NOTIFY_PREFS_KEY, parseNotifyPrefs, serializeNotifyPrefs, type NotifyPrefs } from "../lib/notifyPrefs";
import { localStore, readFrom, writeTo } from "../lib/storage";

// Desktop notifications, kept in this browser. The tab-title dot is not affected by these choices.
export function NotificationsSection() {
  const id = useId();
  const [prefs, setPrefs] = useState<NotifyPrefs>(() => parseNotifyPrefs(readFrom(localStore, NOTIFY_PREFS_KEY)));

  function save(next: NotifyPrefs) {
    setPrefs(next);
    writeTo(localStore, NOTIFY_PREFS_KEY, serializeNotifyPrefs(next));
  }

  return (
    <section aria-labelledby={`${id}-title`} className="grid gap-3">
      <h3 id={`${id}-title`} className="text-lg font-bold text-sand-0">
        Notifications
      </h3>
      <p className="text-caption text-sand-1">Desktop notifications when a run finishes or needs you, on this browser only.</p>
      <div className="grid gap-3">
        <label className="flex min-h-10 items-center gap-3">
          <input
            type="checkbox"
            className="size-5 accent-ember sm:size-4"
            checked={prefs.enabled}
            onChange={(e) => save({ ...prefs, enabled: e.target.checked })}
          />
          <span className="text-sand-0">Show desktop notifications</span>
        </label>
        <label className="flex min-h-10 items-center gap-3">
          <input
            type="checkbox"
            className="size-5 accent-ember sm:size-4"
            checked={prefs.showText}
            disabled={!prefs.enabled}
            onChange={(e) => save({ ...prefs, showText: e.target.checked })}
          />
          <span className={prefs.enabled ? "text-sand-0" : "text-sand-2"}>Show the question or answer text in them</span>
        </label>
        <p className="text-caption text-sand-2">With the text hidden, a notification only says that Prophet needs you or has finished.</p>
      </div>
    </section>
  );
}
