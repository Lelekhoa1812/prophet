import { useEffect, useState } from "react";
import { connectionNotice, reachable, RECHECK_MS, RESTORED_HOLD_MS, type ConnectionNotice } from "./connection";

const askServer = () => fetch("/api/health", { cache: "no-store", signal: AbortSignal.timeout(4000) });

// The current connection notice for the page: the offline line while Prophet cannot be reached, "Back online." for a short
// hold after it returns, otherwise null. The browser's online and offline events prompt a check; the server's answer decides.
export function useConnection(): ConnectionNotice | null {
  const [notice, setNotice] = useState<ConnectionNotice | null>(null);

  useEffect(() => {
    let online = true;
    const set = (next: boolean) => {
      const n = connectionNotice(online, next);
      online = next;
      if (n) setNotice(n);
    };
    let latest = 0;                       // only the newest check may change the notice
    let timer: number | undefined;
    const check = async () => {
      const mine = ++latest;
      window.clearTimeout(timer);
      const ok = await reachable(navigator.onLine !== false, askServer);
      if (mine !== latest) return;
      set(ok);
      if (navigator.onLine === false) timer = window.setTimeout(check, RECHECK_MS);
    };
    void check();                         // a page opened while offline says so from the start
    window.addEventListener("offline", check);
    window.addEventListener("online", check);
    return () => {
      latest = -1;
      window.clearTimeout(timer);
      window.removeEventListener("offline", check);
      window.removeEventListener("online", check);
    };
  }, []);

  useEffect(() => {
    if (notice?.tone !== "restored") return;
    const timer = window.setTimeout(() => setNotice(null), RESTORED_HOLD_MS);
    return () => window.clearTimeout(timer);
  }, [notice]);

  return notice;
}
