import { useEffect, useState } from "react";
import { addWatch, listWatches, removeWatch, stateWords, type ForecastWatch } from "../lib/forecastWatch";

// Forecast watches. ForecastWatchPanel lists every watched step and its state; ForecastWatchToggle watches or stops watching one
// stored step. A notice is shown when the state last changed, not on every check.

function WatchLine({ w }: { w: ForecastWatch }) {
  return (
    <li className="grid gap-1 border-t border-sand-2/20 py-2 first:border-t-0">
      <p className="text-sand-0">
        <span className="font-semibold">{stateWords(w.state)}</span>
        <span className="block line-clamp-2">{w.title || "A saved forecast"}</span>
      </p>
      {w.message && <p>{w.message.replace(/^Can't be watched: (.)/, (_, c: string) => c.toUpperCase())}</p>}
      {w.notice && <p className="text-sand-2">Changed on {new Date(w.notice.at).toLocaleString()}.</p>}
    </li>
  );
}

export function ForecastWatchPanel() {
  const [watches, setWatches] = useState<ForecastWatch[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    listWatches()
      .then(setWatches)
      .catch(() => setError("Couldn't load the watched forecasts. Try again."));
  }, []);
  if (error) return <p className="text-caption text-bad">{error}</p>;
  if (!watches) return <p className="text-caption text-sand-1">Loading the watched forecasts…</p>;
  if (watches.length === 0)
    return <p className="text-caption text-sand-1">You are not watching any forecast. Open a finished forecast and choose “Watch this forecast” to be shown when a real figure leaves its range.</p>;
  return (
    <ul className="grid gap-1 text-caption text-sand-1">
      {watches.map((w) => (
        <WatchLine key={w.id} w={w} />
      ))}
    </ul>
  );
}

export function ForecastWatchToggle({ missionId, step }: { missionId: string; step: number }) {
  const [watchId, setWatchId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    listWatches()
      .then((all) => setWatchId(all.find((w) => w.mission_id === missionId && w.step === step)?.id ?? null))
      .catch(() => setWatchId(null));
  }, [missionId, step]);
  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      if (watchId) {
        await removeWatch(watchId);
        setWatchId(null);
      } else {
        setWatchId((await addWatch(missionId, step)).id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "The watch could not be changed.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="inline-flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={toggle}
        disabled={busy}
        aria-pressed={watchId !== null}
        className="rounded-md border border-sand-2/30 px-2.5 py-1 text-sm text-sand-1 hover:text-sand-0 disabled:opacity-50"
      >
        {watchId ? "Stop watching" : "Watch this forecast"}
      </button>
      {error && <p className="text-caption text-bad">{error}</p>}
    </div>
  );
}
