import { useEffect, useRef, useState } from "react";
import { api, type Notebook } from "./api";
import { errorMessage, isGone } from "./format";
import { NOTEBOOK_POLL_MIN_MS, nextNotebookDelay } from "./pollDelay";
import { isWorking } from "./utils";

// Loads one notebook: its sources, kept tables and turns. Polls while a source is being checked or a turn is running or
// waiting for an answer, and stops when everything is settled. Each turn's own events are followed by useMission. A poll that
// finds nothing new waits longer each time (up to 8 s), and an unchanged notebook does not re-render.
export function useNotebook(id: string | null) {
  const [notebook, setNotebook] = useState<Notebook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const lastJson = useRef<string | null>(null);
  const delay = useRef(NOTEBOOK_POLL_MIN_MS);

  useEffect(() => {
    setNotebook(null);
    setError(null);
  }, [id]);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    lastJson.current = null;
    delay.current = NOTEBOOK_POLL_MIN_MS;

    const run = async () => {
      try {
        const nb = await api.notebook(id);
        if (cancelled) return;
        const json = JSON.stringify(nb);
        const changed = json !== lastJson.current;
        if (changed) {
          lastJson.current = json;
          setNotebook(nb);
        }
        setError(null);
        delay.current = nextNotebookDelay(changed, delay.current);
        const checking = nb.sources.some((s) => s.status === "profiling");
        const active = nb.turns.some((t) => isWorking(t.status) || t.status === "waiting_user");
        if (checking || active) timer = setTimeout(run, delay.current);
      } catch (err) {
        if (cancelled) return;
        if (isGone(err)) {
          setError("This notebook no longer exists.");
          return;
        }
        setError(errorMessage(err, "Couldn't load this notebook. Retrying."));
        timer = setTimeout(run, 4000);
      }
    };

    void run();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [id, nonce]);

  return { notebook, error, refresh: () => setNonce((n) => n + 1) };
}
