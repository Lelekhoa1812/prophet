import { useEffect, useRef } from "react";
import { api } from "./api";
import { type Tracked, finishNotices, statusMap } from "./finishNotice";
import { notifyDone } from "./notify";

// Checks the forecast and notebook lists every 15 seconds and announces a run that finished while it was not on screen. The
// lists are not re-rendered here; only the notice is sent. A failed check is retried at the next interval.
export function useFinishNotices(openMissionId: string | null, openNotebookId: string | null) {
  const prev = useRef<Map<string, string | null> | null>(null);
  const open = useRef({ openMissionId, openNotebookId });
  open.current = { openMissionId, openNotebookId };

  useEffect(() => {
    let live = true;
    const check = async () => {
      try {
        const [missions, notebooks] = await Promise.all([api.missions(), api.notebooks()]);
        if (!live) return;
        const items: Tracked[] = [
          ...missions.map((m) => ({ key: `m:${m.id}`, id: m.id, status: m.status, title: m.title || m.goal, notebookId: null })),
          ...notebooks.map((n) => ({ key: `n:${n.id}`, id: n.id, status: n.status, title: n.title, notebookId: n.id })),
        ];
        const before = prev.current;
        prev.current = statusMap(items);
        for (const n of finishNotices(before, items, open.current)) {
          notifyDone(n.kind === "answer" ? "Answer ready" : "Prophet couldn't finish", n.title);
        }
      } catch {
        /* the next check tries again */
      }
    };
    void check();
    const t = window.setInterval(check, 15000);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, []);
}
