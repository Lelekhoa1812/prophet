import { useEffect, useRef } from "react";
import { api } from "./api";
import { type Tracked, finishNotices, statusMap } from "./finishNotice";
import { notifyDone } from "./notify";
import { pollMs } from "./pollPolicy";

// Checks the forecast and notebook lists every 15 seconds (a minute in a hidden tab) and announces a run that finished while it
// was not on screen. The lists are not re-rendered here; only the notice is sent. A failed check is retried after a longer
// wait each time (see pollMs), so a dead API is not hammered.
export function useFinishNotices(openMissionId: string | null, openNotebookId: string | null) {
  const prev = useRef<Map<string, string | null> | null>(null);
  const open = useRef({ openMissionId, openNotebookId });
  open.current = { openMissionId, openNotebookId };

  useEffect(() => {
    let live = true;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const schedule = () => {
      if (!live) return;
      timer = setTimeout(check, pollMs({ base: 15000, hiddenBase: 60000, hidden: document.hidden, failures }));
    };
    const check = async () => {
      try {
        const [missions, notebooks] = await Promise.all([api.missions(), api.notebooks()]);
        if (!live) return;
        const items: Tracked[] = [
          ...missions.map((m) => ({ key: `m:${m.id}`, id: m.id, status: m.status, title: m.title || m.goal, notebookId: null })),
          ...notebooks.map((n) => ({ key: `n:${n.id}`, id: n.id, status: n.status, title: n.title, notebookId: n.id })),
        ];
        failures = 0;
        const before = prev.current;
        prev.current = statusMap(items);
        for (const n of finishNotices(before, items, open.current)) {
          notifyDone(n.kind === "answer" ? "Answer ready" : "Prophet couldn't finish", n.title);
        }
      } catch {
        failures += 1;
        /* the next check tries again, after a longer wait */
      }
      schedule();
    };
    void check();
    const onVisible = () => {
      if (!document.hidden && live) {
        clearTimeout(timer);
        void check();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      live = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);
}
