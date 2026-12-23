import { useEffect, useRef, useState } from "react";
import { api, type NotebookSharing } from "../lib/api";
import { errorMessage } from "../lib/format";
import { sharingSummary } from "../lib/sharingSummary";
import { Button } from "./ui";

// What this notebook may share (A7-12): web research on or off, paid search on or off, and which model providers may receive
// its data. The summary is always visible so a person can see what is enabled; the controls open on demand. Changes apply to
// questions asked after the change, and to automatic parts that start after it.
// The controls are never disabled while a change saves: a disabled control drops keyboard focus. A change made during a save
// is ignored, and the panel says it is saving.
export function SharingPanel({ notebookId }: { notebookId: string }) {
  const [sharing, setSharing] = useState<NotebookSharing | null>(null);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const busy = useRef(false);

  useEffect(() => {
    let live = true;
    setSharing(null);
    setLoadError(null);
    api
      .notebookSharing(notebookId)
      .then((s) => {
        if (live) setSharing(s);
      })
      .catch((err) => {
        if (live) setLoadError(errorMessage(err, "Sharing settings could not be loaded."));
      });
    return () => {
      live = false;
    };
  }, [notebookId, attempt]);

  if (loadError && !sharing) {
    return (
      <div className="mb-3 flex flex-wrap items-center gap-3 text-caption">
        <p role="alert" className="text-bad">
          {loadError}
        </p>
        <Button variant="ghost" size="sm" onClick={() => setAttempt((n) => n + 1)}>
          Try again
        </Button>
      </div>
    );
  }
  if (!sharing) return null;

  const allowed = sharing.providers ?? sharing.available.map((p) => p.name);
  const summary = sharingSummary(sharing);

  async function save(patch: { web_research?: boolean; paid_search?: boolean; providers?: string[] | null }) {
    if (busy.current) return;
    busy.current = true;
    setSaving(true);
    setError(null);
    try {
      setSharing(await api.setNotebookSharing(notebookId, patch));
    } catch (err) {
      setError(errorMessage(err, "Sharing settings could not be saved. Try again."));
    } finally {
      busy.current = false;
      setSaving(false);
    }
  }

  function toggleProvider(name: string, on: boolean) {
    if (!sharing) return;
    const next = on ? [...allowed, name] : allowed.filter((n) => n !== name);
    const everyone = sharing.available.every((p) => next.includes(p.name));
    void save({ providers: everyone ? null : next });
  }

  return (
    <section aria-label="Data sharing for this notebook" className="mb-3 rounded-xl border border-sand-2/30 p-3 text-caption">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="min-w-0 text-sand-1">
          <span className="font-semibold text-sand-0">Sharing:</span> {summary}
        </p>
        <Button variant="ghost" size="sm" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
          {open ? "Close" : "Change sharing"}
        </Button>
      </div>

      {error && (
        <p role="alert" className="mt-2 text-bad">
          {error}
        </p>
      )}
      <p role="status" className="mt-2 text-sand-2">
        {saving ? "Saving…" : ""}
      </p>

      {open && (
        <div aria-busy={saving} className="mt-3 grid gap-4">
          <fieldset className="grid gap-4">
            <legend className="sr-only">Data sharing for this notebook</legend>

            <label className="flex min-h-10 items-start gap-3">
              <input
                type="checkbox"
                className="mt-0.5 size-5 accent-ember sm:size-4"
                checked={sharing.web_research}
                onChange={(e) => void save({ web_research: e.target.checked })}
              />
              <span className="grid gap-0.5">
                <span className="text-sand-0">Web research</span>
                <span className="text-sand-1">
                  {sharing.web_research
                    ? "Prophet may search and read public web pages for questions in this notebook."
                    : "Prophet will not search or read web pages for questions in this notebook."}
                </span>
              </span>
            </label>

            <label className="flex min-h-10 items-start gap-3">
              <input
                type="checkbox"
                className="mt-0.5 size-5 accent-ember sm:size-4"
                checked={sharing.paid_search === true}
                onChange={(e) => void save({ paid_search: e.target.checked })}
              />
              <span className="grid gap-0.5">
                <span className="text-sand-0">Use your paid search keys</span>
                <span className="text-sand-1">
                  {sharing.paid_search === true
                    ? "Searches for this notebook may use your paid search keys."
                    : "Searches for this notebook use only the free search engines."}
                </span>
              </span>
            </label>

            <div className="grid gap-2">
              <p className="text-sand-0">Model providers that may receive this notebook&apos;s data</p>
              <ul className="grid gap-2">
                {sharing.available.map((p) => {
                  const checked = allowed.includes(p.name);
                  const status = p.ready ? "ready" : p.enabled ? "no key yet" : "turned off in Settings";
                  return (
                    <li key={p.name}>
                      <label className="flex min-h-10 items-center gap-3">
                        <input
                          type="checkbox"
                          className="size-5 accent-ember sm:size-4"
                          checked={checked}
                          onChange={(e) => toggleProvider(p.name, e.target.checked)}
                        />
                        <span className="text-sand-0">{p.label}</span>
                        <span className="text-sand-2">({status})</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
              <p className="text-sand-2">Unticking a provider stops this notebook sending its data to that provider.</p>
            </div>
          </fieldset>
        </div>
      )}
    </section>
  );
}
