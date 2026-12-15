import { useEffect, useState } from "react";
import { connectionNotice, RESTORED_HOLD_MS, type ConnectionNotice } from "./connection";

// The current connection notice for the page: the offline line while the browser is offline, "Back online." for a short
// hold after it returns, otherwise null. Listens to the browser's own online and offline events.
export function useConnection(): ConnectionNotice | null {
  const [notice, setNotice] = useState<ConnectionNotice | null>(null);

  useEffect(() => {
    let online = true;
    const set = (next: boolean) => {
      const n = connectionNotice(online, next);
      online = next;
      if (n) setNotice(n);
    };
    const onOffline = () => set(false);
    const onOnline = () => set(true);
    // A page opened while offline shows the offline line from the start.
    if (navigator.onLine === false) set(false);
    window.addEventListener("offline", onOffline);
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", onOnline);
    };
  }, []);

  useEffect(() => {
    if (notice?.tone !== "restored") return;
    const timer = window.setTimeout(() => setNotice(null), RESTORED_HOLD_MS);
    return () => window.clearTimeout(timer);
  }, [notice]);

  return notice;
}
