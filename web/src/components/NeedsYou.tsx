import { MessageCircleQuestion } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type NeedsYouItem } from "../lib/api";

// Runs waiting for the person's answer, wherever they are. Runs take minutes, so people start several and leave; this
// keeps the ones blocked on them in sight. Checked every 10 seconds against the local server; hidden when none wait.
export function NeedsYou({ onOpenMission, onOpenNotebook }: { onOpenMission: (id: string) => void; onOpenNotebook: (id: string) => void }) {
  const [items, setItems] = useState<NeedsYouItem[]>([]);

  useEffect(() => {
    let live = true;
    const load = () => api.needsYou().then((r) => live && setItems(r.items)).catch(() => undefined);
    load();
    const t = window.setInterval(load, 10000);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, []);

  if (items.length === 0) return null;
  return (
    <section aria-label="Waiting for your answer" className="grid gap-1.5 rounded-lg border border-ember/40 bg-ember/10 p-2.5">
      <h2 className="flex items-center gap-1.5 text-caption font-semibold text-ember">
        <MessageCircleQuestion aria-hidden="true" className="size-4" />
        {items.length === 1 ? "1 run needs your answer" : `${items.length} runs need your answer`}
      </h2>
      <ul className="grid gap-0.5">
        {items.slice(0, 5).map((it) => (
          <li key={it.id}>
            <button
              type="button"
              onClick={() => (it.notebook_id ? onOpenNotebook(it.notebook_id) : onOpenMission(it.id))}
              className="w-full truncate rounded-md px-2 py-1 text-left text-caption text-sand-0 hover:bg-night-2"
            >
              {it.notebook_title ? `${it.notebook_title} · ${it.title}` : it.title}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
