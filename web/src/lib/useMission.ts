import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Mission } from "./api";
import { errorMessage, isGone } from "./format";
import { pollMs } from "./pollPolicy";
import { isCheckpoint } from "./utils";

// A hidden tab is not on screen, so it polls less often. Read at each scheduling, so a tab that comes back is current.
const pageHidden = () => typeof document !== "undefined" && document.hidden;

// What the console has already shown of one mission: the last event seq and the last step index. step stays null until
// the first full load, so a poll with a null step asks for the whole snapshot.
type Cursor = { id: string | null; seq: number; step: number };

// A poll after the first load: only the events and steps newer than the cursor come back. The API client has no step
// cursor, so this request names both values itself.
async function fetchNewer(id: string, seq: number, step: number): Promise<Mission> {
  const res = await fetch(`/api/missions/${encodeURIComponent(id)}?after=${seq}&after_step=${step}`, { cache: "no-store" });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON: keep the status text */
    }
    throw new ApiError(detail, res.status);
  }
  return (await res.json()) as Mission;
}

// Rows already shown stay; a row that comes back again replaces its copy, so a repeat is harmless. Rows stay in key order.
function mergeRows<T>(shown: T[], fresh: T[], key: (row: T) => number): T[] {
  const byKey = new Map<number, T>();
  for (const row of [...shown, ...fresh]) byKey.set(key(row), row);
  return [...byKey.values()].sort((a, b) => key(a) - key(b));
}

// Polls one mission. After the first load each poll fetches only the events and steps newer than the cursor and merges
// them in; the rest of the snapshot (status, progress, outcome, questions) is replaced each time. Polling stops on a
// finished mission and slows while the mission waits for an answer.
export function useMission(id: string | null) {
  const [mission, setMission] = useState<Mission | null>(null);
  const [error, setError] = useState<string | null>(null);
  // True once the round is gone (deleted): polling has stopped for good, so the console must not say it is retrying.
  const [gone, setGone] = useState(false);
  const [nonce, setNonce] = useState(0);
  // The cursor is only set after a load that filled the mission state, and cleared whenever that state is cleared.
  const cursorRef = useRef<Cursor>({ id: null, seq: 0, step: -1 });
  const loadedRef = useRef(false);

  useEffect(() => {
    if (!id) {
      cursorRef.current = { id: null, seq: 0, step: -1 };
      loadedRef.current = false;
      setMission(null);
      setError(null);
      setGone(false);
      return;
    }
    if (cursorRef.current.id !== id) {
      cursorRef.current = { id, seq: 0, step: -1 };
      loadedRef.current = false;
      setMission(null);
      setGone(false);
    }

    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // One poll chain at a time: a return to the tab during a poll does not start a second chain.
    let busy = false;
    let failures = 0;

    const run = async (): Promise<void> => {
      if (busy) return;
      busy = true;
      try {
        const cursor = cursorRef.current;
        const delta = loadedRef.current;
        const snap = delta ? await fetchNewer(id, cursor.seq, cursor.step) : await api.mission(id, 0);
        if (cancelled) return;
        const lastEvent = snap.events[snap.events.length - 1];
        const lastStep = snap.steps[snap.steps.length - 1];
        cursorRef.current = {
          id,
          seq: lastEvent ? lastEvent.seq : cursor.seq,
          step: lastStep ? lastStep.idx : cursor.step,
        };
        loadedRef.current = true;
        setMission((prev) => {
          if (!delta || !prev || prev.id !== id) return snap;
          return {
            ...snap,
            events: mergeRows(prev.events, snap.events, (e) => e.seq),
            steps: mergeRows(prev.steps, snap.steps, (s) => s.idx),
          };
        });
        setError(null);
        failures = 0;
        const live = snap.status === "created" || snap.status === "running";
        const waiting = snap.status === "waiting_user";
        const paused = isCheckpoint(snap.status) || snap.status === "interrupted";
        // Short while the mission runs, so answer text appears as the model writes it; slower in a hidden tab.
        // A checkpoint or interrupted turn can continue on its own or from another tab, so polling stays on.
        if (live) timer = setTimeout(run, pollMs({ base: 300, hiddenBase: 3000, hidden: pageHidden(), failures: 0 }));
        else if (waiting || paused) timer = setTimeout(run, pollMs({ base: 4000, hiddenBase: 15000, hidden: pageHidden(), failures: 0 }));
      } catch (err) {
        if (cancelled) return;
        if (isGone(err)) {
          setGone(true);
          setError("This round no longer exists.");
          return;
        }
        // Each failure waits longer (4 s, 8 s, ... up to 30 s), so a dead API is not hammered.
        failures += 1;
        setError(errorMessage(err, "Lost contact with the API; retrying"));
        timer = setTimeout(run, pollMs({ base: 4000, hiddenBase: 4000, hidden: pageHidden(), failures }));
      } finally {
        busy = false;
      }
    };

    // Back in the tab: a waiting poll runs now instead of at its slow hidden interval.
    const onVisible = () => {
      if (cancelled || pageHidden() || busy) return;
      clearTimeout(timer);
      void run();
    };

    void run();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [id, nonce]);

  return { mission, error, gone, refresh: () => setNonce((n) => n + 1) };
}
