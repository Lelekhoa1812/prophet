import { ChevronRight } from "lucide-react";
import { useId, useState } from "react";
import { api } from "../lib/api";
import { errorMessage } from "../lib/format";
import { Button } from "./ui";

// The notebook's standing instructions (roadmap item 21): units, currency, fiscal calendar, known events. The API already gives
// them to the analyst on every question in the notebook; this is the place to edit them. Changes apply to questions asked after
// the save, not to a question already running.
const MAX = 2000;

export function InstructionsPanel({ notebookId, initial }: { notebookId: string; initial: string }) {
  const id = useId();
  const [text, setText] = useState(initial);
  const [saved, setSaved] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const dirty = text !== saved;

  async function save() {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      await api.patchNotebook(notebookId, { instructions: text });
      setSaved(text);
      setMessage("Saved. Applies to questions asked from now on.");
    } catch (err) {
      setError(errorMessage(err, "The instructions could not be saved. Try again."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <details className="group mb-3 rounded-xl border border-sand-2/30 text-caption">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-xl px-3 py-2 hover:bg-night-2 [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-sand-1 transition-transform group-open:rotate-90 motion-reduce:transition-none" />
        <span className="font-semibold text-sand-0">Standing instructions</span>
        <span className="min-w-0 truncate text-sand-1">{dirty ? "Not saved yet" : saved.trim() ? saved.trim() : "None set"}</span>
      </summary>
      <div className="px-3 pb-3">
        <label htmlFor={id} className="text-sand-1">
          Given to the analyst on every question in this notebook, such as units, currency, fiscal calendar or known events.
        </label>
        <textarea
          id={id}
          value={text}
          maxLength={MAX}
          rows={3}
          disabled={saving}
          onChange={(e) => setText(e.target.value)}
          className="mt-2 w-full rounded-lg border border-sand-2/40 bg-night-1 p-2 text-sand-0 focus:border-sand-1 focus:outline-none"
          placeholder="For example: all values in AUD; financial year ends 30 June."
        />
        <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
          <span className="text-sand-2">
            {text.length} of {MAX} characters
          </span>
          <Button size="sm" onClick={() => void save()} disabled={!dirty || saving}>
            {saving ? "Saving" : "Save instructions"}
          </Button>
        </div>
        {message && (
          <p role="status" className="mt-2 text-sand-1">
            {message}
          </p>
        )}
        {error && (
          <p role="alert" className="mt-2 text-bad">
            {error}
          </p>
        )}
      </div>
    </details>
  );
}
