import { Columns2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type SameQuestionRun } from "../lib/api";
import type { SelectableModel } from "../lib/useModels";
import { statusInfo } from "../lib/utils";
import { Markdown } from "./Markdown";

// Other runs of this same question (made by "Run again with another model"), and a side-by-side view of two answers.
// Comparing models is a robustness check: when two models land far apart, the answer depends on the model, not only on
// the evidence. Each column names its model; the answers are shown exactly as stored, labels included.
export function CompareRuns({
  missionId,
  answer,
  model,
  models,
  refreshKey,
}: {
  missionId: string;
  answer: string;
  model: string | null;
  models: SelectableModel[];
  refreshKey: unknown;
}) {
  const [runs, setRuns] = useState<SameQuestionRun[]>([]);
  const [open, setOpen] = useState<SameQuestionRun | null>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);
  const label = (id: string | null) => {
    if (!id) return "Default models";
    const m = models.find((x) => x.id === id);
    return m ? `${m.providerLabel} · ${m.label}` : id;
  };

  useEffect(() => {
    let live = true;
    api
      .sameQuestion(missionId)
      .then((r) => live && setRuns(r.runs))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [missionId, refreshKey]);

  useEffect(() => {
    if (!open) return;
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (runs.length === 0) return null;
  return (
    <section aria-label="Other runs of this question" className="grid gap-1.5">
      <p className="flex items-center gap-1.5 text-caption text-sand-2">
        <Columns2 aria-hidden="true" className="size-3.5" />
        Also asked on
      </p>
      <ul className="flex flex-wrap gap-2">
        {runs.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              onClick={() => setOpen(r)}
              className="rounded-full border border-sand-2/30 px-3 py-1.5 text-caption text-sand-0 transition-colors hover:border-ember hover:text-ember"
            >
              {label(r.model)} · {statusInfo(r.status).label} · Compare
            </button>
          </li>
        ))}
      </ul>
      {open && (
        <div className="fixed inset-0 z-[60] grid place-items-center bg-night-0/70 p-4" onMouseDown={() => setOpen(null)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="compare-title"
            className="grid max-h-[88vh] w-full max-w-6xl grid-rows-[auto_minmax(0,1fr)] overflow-hidden rounded-xl border border-sand-2/30 bg-night-1 shadow-2xl"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-sand-2/20 px-4 py-3">
              <h2 id="compare-title" className="text-lg font-bold">
                Same question, two models
              </h2>
              <button
                ref={closeBtn}
                type="button"
                aria-label="Close the comparison"
                onClick={() => setOpen(null)}
                className="grid size-9 place-items-center rounded-lg text-sand-1 hover:bg-night-2 hover:text-sand-0"
              >
                <X aria-hidden="true" className="size-4" />
              </button>
            </div>
            <div className="grid min-h-0 grid-cols-1 divide-sand-2/20 overflow-y-auto md:grid-cols-2 md:divide-x">
              {[
                { title: `This run · ${label(model)}`, text: answer, status: "completed" },
                { title: `${label(open.model)} · ${statusInfo(open.status).label}`, text: open.answer, status: open.status },
              ].map((col) => (
                <article key={col.title} className="grid content-start gap-3 p-4">
                  <h3 className="text-caption font-semibold text-sand-1">{col.title}</h3>
                  {col.text ? (
                    <Markdown text={col.text} className="text-base leading-[1.6]" />
                  ) : (
                    <p className="text-base text-sand-2">No answer yet.</p>
                  )}
                </article>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
