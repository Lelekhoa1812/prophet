import { FileDown, ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useState } from "react";
import { api, missionMarkdownUrl, type Feedback } from "../lib/api";
import { cn } from "../lib/utils";
import { IconButton } from "./ui";

const DOWN_REASONS = ["wrong figure", "missed the question", "too long", "too vague", "slow", "other"];

// Rate a finished answer (thumbs up or down, with a reason for down) and take it away as Markdown. The rating is stored
// against the answer, so the usage view can show what people found wrong. Pressing the same thumb again clears it.
export function AnswerFeedback({ missionId }: { missionId: string }) {
  const [current, setCurrent] = useState<Feedback | null>(null);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    let live = true;
    api.feedback(missionId).then((r) => live && setCurrent(r.feedback)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, [missionId]);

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
      <div role="group" aria-label="Rate this answer" className="flex items-center gap-0.5">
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
    </div>
  );
}
