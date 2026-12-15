import { FileDown, Flag, Repeat, RotateCw, SearchCheck, ThumbsDown, ThumbsUp, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, missionMarkdownUrl, type AnswerFlag, type Feedback } from "../lib/api";
import { cn } from "../lib/utils";
import type { SelectableModel } from "../lib/useModels";
import { IconButton } from "./ui";

const DOWN_REASONS = ["wrong figure", "missed the question", "wrong source", "unsupported claim", "stale data", "too long", "too vague", "slow", "other"];

// Rate a finished answer (thumbs up or down, with a reason for down) and take it away as Markdown. The rating is stored
// against the answer, so the usage view can show what people found wrong. Pressing the same thumb again clears it.
export function AnswerFeedback({
  missionId,
  refreshKey = 0,
  onRecheck,
  rerun,
}: {
  missionId: string;
  // Bumped when a passage is flagged in the answer above, so the list of flagged passages is read again.
  refreshKey?: number;
  // Draft a follow-up asking for the flagged passages to be checked against the sources and corrected.
  onRecheck?: (quotes: string[]) => void;
  // Run the same question again, as a new run beside this one: on the same model (Regenerate), or on another (Run again with).
  // A null model means the answer used the default chain, so the new run uses it too.
  rerun?: { models: SelectableModel[]; current: string | null; onRun: (modelId: string | null) => void };
}) {
  const [current, setCurrent] = useState<Feedback | null>(null);
  const [flags, setFlags] = useState<AnswerFlag[]>([]);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    let live = true;
    api
      .feedback(missionId)
      .then((r) => {
        if (!live) return;
        setCurrent(r.feedback);
        setFlags(r.flags ?? []);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [missionId, refreshKey]);

  async function unflag(id: number) {
    try {
      await api.removeFlag(missionId, id);
      setFlags((fs) => fs.filter((f) => f.id !== id));
      setSaved("Flag removed");
    } catch {
      setSaved("Couldn't remove the flag. Try again.");
    }
  }

  async function rate(rating: "up" | "down" | "clear", reason = "") {
    try {
      const out = await api.sendFeedback(missionId, rating, reason, note);
      setCurrent(rating === "clear" ? null : out);
      setSaved(rating === "clear" ? "Rating cleared" : "Thanks, your rating is saved");
      setAsking(false);
      setNote("");
    } catch {
      setSaved("Couldn't save the rating. Try again.");
    }
  }

  return (
    <div className="grid gap-2">
      <div role="group" aria-label="Rate this answer" className="flex flex-wrap items-center gap-x-0.5 gap-y-1">
        <IconButton
          label={current?.rating === "up" ? "You rated this helpful (press to clear)" : "Helpful"}
          aria-pressed={current?.rating === "up"}
          className={cn("size-9", current?.rating === "up" && "text-ok")}
          icon={<ThumbsUp aria-hidden="true" className="size-4" />}
          onClick={() => void rate(current?.rating === "up" ? "clear" : "up", "great answer")}
        />
        <IconButton
          label={current?.rating === "down" ? `You rated this not helpful: ${current.reason || "no reason"} (press to clear)` : "Not helpful"}
          aria-pressed={current?.rating === "down"}
          aria-expanded={asking}
          className={cn("size-9", current?.rating === "down" && "text-bad")}
          icon={<ThumbsDown aria-hidden="true" className="size-4" />}
          onClick={() => (current?.rating === "down" ? void rate("clear") : setAsking((v) => !v))}
        />
        <a
          href={missionMarkdownUrl(missionId)}
          download
          aria-label="Download this answer as Markdown"
          title="Download as Markdown"
          className="grid size-9 place-items-center rounded-lg text-sand-1 transition-colors hover:bg-night-2 hover:text-sand-0"
        >
          <FileDown aria-hidden="true" className="size-4" />
        </a>
        {rerun && (
          <button
            type="button"
            onClick={() => rerun.onRun(rerun.current)}
            aria-label="Regenerate this answer on the same model"
            title="Regenerate: ask the same question again on the same model, as a new run beside this one"
            className="ml-1 inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-caption text-sand-1 transition-colors hover:bg-night-2 hover:text-sand-0"
          >
            <RotateCw aria-hidden="true" className="size-4" />
            Regenerate
          </button>
        )}
        {rerun && rerun.models.some((m) => m.id !== rerun.current) && (
          <label className="ml-1 inline-flex items-center gap-1.5 text-caption text-sand-1">
            <Repeat aria-hidden="true" className="size-4" />
            <span className="sr-only">Run this question again on another model</span>
            <select
              value=""
              onChange={(e) => e.target.value && rerun.onRun(e.target.value)}
              className="max-w-48 rounded-md border border-sand-2/30 bg-night-1 px-2 py-1 text-caption text-sand-0"
            >
              <option value="">Run again with…</option>
              {[...new Set(rerun.models.map((m) => m.providerLabel))].map((provider) => (
                <optgroup key={provider} label={provider}>
                  {rerun.models
                    .filter((m) => m.providerLabel === provider && m.id !== rerun.current)
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>
          </label>
        )}
        <span role="status" className="ml-1 text-caption text-sand-2">
          {saved}
        </span>
      </div>
      {asking && (
        <fieldset className="grid gap-2 rounded-lg border border-sand-2/30 p-3">
          <legend className="px-1 text-caption text-sand-1">What was wrong?</legend>
          <div className="flex flex-wrap gap-2">
            {DOWN_REASONS.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => void rate("down", r)}
                className="rounded-full border border-sand-2/40 px-3 py-1.5 text-caption text-sand-0 transition-colors hover:border-ember hover:text-ember"
              >
                {r}
              </button>
            ))}
          </div>
          <label className="grid gap-1 text-caption text-sand-1">
            Add a note (optional, sent with the reason you pick)
            <input
              value={note}
              maxLength={500}
              onChange={(e) => setNote(e.target.value)}
              className="rounded-md border border-sand-2/30 bg-night-2 px-2 py-1.5 text-base text-sand-0"
            />
          </label>
        </fieldset>
      )}
      {flags.length > 0 && (
        <section aria-label="Passages flagged as wrong" className="grid gap-1.5">
          <h3 className="flex items-center gap-1.5 text-caption text-sand-1">
            <Flag aria-hidden="true" className="size-3.5 text-bad" />
            {flags.length === 1 ? "1 passage flagged as wrong" : `${flags.length} passages flagged as wrong`}
          </h3>
          <ul className="grid gap-1">
            {flags.map((f) => (
              <li key={f.id} className="flex items-start gap-2 rounded-md border border-bad/30 bg-night-1 px-2.5 py-1.5">
                <q className="min-w-0 flex-1 text-caption text-sand-0 [overflow-wrap:anywhere]">{f.quote}</q>
                <button
                  type="button"
                  aria-label={`Remove the flag on “${f.quote.slice(0, 60)}”`}
                  title="Remove flag"
                  onClick={() => void unflag(f.id)}
                  className="grid size-6 shrink-0 place-items-center rounded text-sand-2 hover:bg-night-2 hover:text-sand-0"
                >
                  <X aria-hidden="true" className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
          {onRecheck && (
            <div>
              <button
                type="button"
                onClick={() => onRecheck(flags.map((f) => f.quote))}
                className="inline-flex items-center gap-1.5 rounded-md border border-sand-2/40 px-2.5 py-1 text-caption text-sand-0 transition-colors hover:border-ember hover:text-ember"
              >
                <SearchCheck aria-hidden="true" className="size-3.5" />
                {flags.length === 1 ? "Ask to recheck this passage" : "Ask to recheck these passages"}
              </button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
