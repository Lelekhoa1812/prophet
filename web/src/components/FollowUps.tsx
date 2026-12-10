import { CornerDownRight, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Suggestions } from "../lib/api";

// Suggested next questions under a finished answer. Rules that read the answer's outcome appear at once; a model's
// proposals replace them when they arrive (and only when they name no figure the answer lacks). Choosing one puts it in
// the box to edit and send: nothing is sent for the person.
export function FollowUps({ missionId, onPick }: { missionId: string; onPick: (text: string) => void }) {
  const [data, setData] = useState<Suggestions | null>(null);

  useEffect(() => {
    let live = true;
    let tries = 0;
    let timer: number | undefined;
    const load = () => {
      api
        .suggestions(missionId)
        .then((s) => {
          if (!live) return;
          setData(s);
          if (s.pending && ++tries < 10) timer = window.setTimeout(load, 2000);
        })
        .catch(() => undefined);
    };
    load();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [missionId]);

  if (!data || data.suggestions.length === 0) return null;
  return (
    <nav aria-label="Suggested follow-up questions" className="grid gap-2">
      <p className="flex items-center gap-1.5 text-caption text-sand-2">
        <Sparkles aria-hidden="true" className="size-3.5" />
        Ask next
      </p>
      <ul className="grid gap-1.5">
        {data.suggestions.map((s) => (
          <li key={s}>
            <button
              type="button"
              onClick={() => onPick(s)}
              className="flex w-full items-start gap-2 rounded-lg border border-sand-2/25 px-3 py-2 text-left text-base text-sand-0 transition-colors hover:border-ember/60 hover:bg-night-2 focus-visible:outline-2 focus-visible:outline-ember"
            >
              <CornerDownRight aria-hidden="true" className="mt-1 size-3.5 shrink-0 text-sand-2" />
              <span>{s}</span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
