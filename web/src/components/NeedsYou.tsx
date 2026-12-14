import { MessageCircleQuestion } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type NeedsYouItem } from "../lib/api";
import { notifyDone } from "../lib/notify";
import { needsKey, noticesFor } from "../lib/needsNotice";

// Runs that need the person, wherever they are: a question to answer, or a run paused at a checkpoint or a spent budget
// (Continue or Answer now). Runs take minutes, so people start several and leave; this keeps the ones blocked on them in
// sight. Checked every 10 seconds against the local server; hidden when none wait. A failed check keeps the last list but
// says it may be out of date, rather than showing stale runs as current.
const REASON_LABEL: Record<string, string> = { question: "Question", paused: "Paused", budget: "Budget spent" };
const REASON_NOTICE: Record<string, string> = {
  question: "Prophet needs your answer",
  paused: "Prophet is paused and waiting for you",
  budget: "Prophet stopped: budget spent",
};

// A run that is open on screen notifies from its own answer view (Turn), so this list skips it: the same event is announced once.
// Runs that are not on screen are announced here when they start to need the person (roadmap item 2, off-screen part). Finished
// and failed runs that are not on screen are not announced yet.
export function NeedsYou({
  onOpenMission,
  onOpenNotebook,
  openMissionId = null,
  openNotebookId = null,
}: {
  onOpenMission: (id: string) => void;
  onOpenNotebook: (id: string) => void;
  openMissionId?: string | null;
  openNotebookId?: string | null;
}) {
  const [items, setItems] = useState<NeedsYouItem[]>([]);
  const [stale, setStale] = useState(false);
  const known = useRef<Set<string> | null>(null);
  const openRef = useRef({ openMissionId, openNotebookId });
  openRef.current = { openMissionId, openNotebookId };

  useEffect(() => {
    let live = true;
    const load = () =>
      api
        .needsYou()
        .then((r) => {
          if (!live) return;
          setItems(r.items);
          setStale(false);
          const before = known.current;
          known.current = new Set(r.items.map(needsKey));
          // The first load only records what is already waiting: opening the page does not announce old questions.
          for (const it of noticesFor(before, r.items, openRef.current)) {
            const where = it.notebook_title ? `${it.notebook_title} · ${it.title}` : it.title;
            notifyDone(REASON_NOTICE[it.reason ?? "question"] ?? "Prophet needs you", where);
          }
        })
        .catch(() => live && setStale(true));
    load();
    const t = window.setInterval(load, 10000);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, []);

  if (items.length === 0) return null;
  return (
    <section aria-label="Runs that need you" className="grid min-w-0 gap-1.5 overflow-hidden rounded-lg border border-ember/40 bg-ember/10 p-2.5">
      <h2 className="flex items-center gap-1.5 text-caption font-semibold text-ember">
        <MessageCircleQuestion aria-hidden="true" className="size-4" />
        {items.length === 1 ? "1 run needs you" : `${items.length} runs need you`}
      </h2>
      {stale && <p className="text-caption text-sand-2">Could not check for updates; this list may be out of date.</p>}
      <ul className="grid min-w-0 gap-0.5">
        {items.slice(0, 5).map((it) => (
          <li key={it.id} className="min-w-0">
            <button
              type="button"
              onClick={() => (it.notebook_id ? onOpenNotebook(it.notebook_id) : onOpenMission(it.id))}
              title={it.notebook_title ? `${it.notebook_title} · ${it.title}` : it.title}
              className="block w-full truncate rounded-md px-2 py-1 text-left text-caption text-sand-0 hover:bg-night-2"
            >
              {it.reason && it.reason !== "question" && <span className="font-semibold text-ember">{REASON_LABEL[it.reason]} · </span>}
              {it.notebook_title ? `${it.notebook_title} · ${it.title}` : it.title}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
