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
    <section aria-label="Standing instructions for this notebook" className="mb-3 rounded-xl border border-sand-2/30 p-3 text-caption">
      <label htmlFor={id} className="grid gap-1">
        <span className="font-semibold text-sand-0">Standing instructions</span>
        <span className="text-sand-1">
          Given to the analyst on every question in this notebook, such as units, currency, fiscal calendar or known events.
        </span>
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
    </section>
  );
}
