import { BookOpen, Bookmark, Keyboard, LineChart, ScrollText, MessageSquare, Moon, Plus, Search, Settings } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, auditUrl, type SavedPrompt, type SearchHit } from "../lib/api";
import { errorMessage } from "../lib/format";
import { fillPrompt, insertIntoComposer } from "../lib/insert";
import { toggleTheme } from "../lib/theme";
import { useModalFocus } from "../lib/useModalFocus";
import { cn } from "../lib/utils";
import { OPEN_SHORTCUTS_EVENT } from "./ShortcutSheet";

type Action = { id: string; label: string; hint: string; icon: ReactNode; run: () => void };

const AUDIT_RANGES: [number, string][] = [
  [1, "last 24 hours"],
  [7, "last 7 days"],
  [30, "last 30 days"],
  [90, "last 90 days"],
];

// The question open on screen, from the address (/c/<id>), or null.
function openRunId(): string | null {
  const m = window.location.pathname.match(/^\/c\/([0-9a-f]{32})$/);
  return m ? m[1] : null;
}

// Ctrl+K (or Cmd+K): one box to find any notebook, question or answer by its words, and to start, open settings or switch
// the theme. Arrow keys move, Enter opens, Escape closes. Search runs on the server over titles, questions and answers, so a
// figure quoted in an answer finds it again.
export function CommandPalette({
  onOpenForecast,
  onOpenNotebook,
  onNewNotebook,
  onNewForecast,
  onOpenSettings,
}: {
  onOpenForecast: (id: string) => void;
  onOpenNotebook: (id: string) => void;
  onNewNotebook: () => void;
  onNewForecast: () => void;
  onOpenSettings: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [terms, setTerms] = useState<string[]>([]);
  const [active, setActive] = useState(0);
  const [loading, setLoading] = useState(false);
  const [prompts, setPrompts] = useState<SavedPrompt[]>([]);
  const [filling, setFilling] = useState<SavedPrompt | null>(null);
  // Deleting a saved prompt asks first (it cannot be undone). A failed delete keeps the prompt and says why.
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  // A prompt that is opened or closed starts with no delete question open and no error from an earlier one.
  useEffect(() => {
    setConfirmingDelete(false);
    setDeleteError(null);
  }, [filling]);
  const [values, setValues] = useState<Record<string, string>>({});
  const input = useRef<HTMLInputElement>(null);
  const returnTo = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => {
          if (!v) returnTo.current = document.activeElement as HTMLElement | null;
          return !v;
        });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (open) {
      setQ("");
      setHits([]);
      setActive(0);
      setFilling(null);
      api.prompts().then((r) => setPrompts(r.prompts)).catch(() => setPrompts([]));
      window.setTimeout(() => input.current?.focus(), 0);
    } else {
      returnTo.current?.focus?.();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const text = q.trim();
    if (text.length < 2) {
      setHits([]);
      return;
    }
    let live = true;
    setLoading(true);
    const t = window.setTimeout(() => {
      api
        .search(text)
        .then((r) => {
          if (!live) return;
          setHits(r.results);
          setTerms(r.terms ?? []);
        })
        .catch(() => live && setHits([]))
        .finally(() => live && setLoading(false));
    }, 180);
    return () => {
      live = false;
      window.clearTimeout(t);
    };
  }, [q, open]);

  const close = () => setOpen(false);
  const dialog = useRef<HTMLDivElement>(null);
  useModalFocus({ open, container: dialog, initial: input, onClose: close });
  const actions: Action[] = useMemo(
    () => [
      { id: "new-forecast", label: "New quick forecast", hint: "Start", icon: <Plus aria-hidden="true" className="size-4" />, run: onNewForecast },
      { id: "new-notebook", label: "New notebook", hint: "Start", icon: <BookOpen aria-hidden="true" className="size-4" />, run: onNewNotebook },
      { id: "settings", label: "Open settings", hint: "Settings", icon: <Settings aria-hidden="true" className="size-4" />, run: onOpenSettings },
      {
        id: "shortcuts",
        label: "Keyboard shortcuts",
        hint: "Help",
        icon: <Keyboard aria-hidden="true" className="size-4" />,
        run: () => window.dispatchEvent(new Event(OPEN_SHORTCUTS_EVENT)),
      },
      // The audit log for a chosen period, or for the run on screen (gap analysis 2026-12-11: only the last 30 days could
      // be downloaded from the interface, though the API takes any range and one run).
      ...AUDIT_RANGES.map(([days, words]) => ({
        id: `audit-${days}`,
        label: `Download the audit log (${words}, CSV)`,
        hint: "Export",
        icon: <ScrollText aria-hidden="true" className="size-4" />,
        run: () => window.open(auditUrl(Date.now() / 1000 - days * 86400), "_blank", "noopener"),
      })),
      ...(openRunId()
        ? [
            {
              id: "audit-run",
              label: "Download the audit log of the open question (CSV)",
              hint: "Export",
              icon: <ScrollText aria-hidden="true" className="size-4" />,
              run: () => window.open(auditUrl(null, "csv", openRunId() ?? undefined), "_blank", "noopener"),
            },
          ]
        : []),
      { id: "theme", label: "Switch light or dark theme", hint: "View", icon: <Moon aria-hidden="true" className="size-4" />, run: () => void toggleTheme() },
    ],
    // open: the run on screen is read each time the palette opens.
    [onNewForecast, onNewNotebook, onOpenSettings, open],
  );
  const shownActions = q.trim() ? actions.filter((a) => a.label.toLowerCase().includes(q.trim().toLowerCase())) : actions;
  const needle = q.trim().toLowerCase();
  const shownPrompts = needle
    ? prompts.filter((p) => p.title.toLowerCase().includes(needle) || p.body.toLowerCase().includes(needle)).slice(0, 8)
    : prompts.slice(0, 5);
  const usePrompt = (p: SavedPrompt, text: string) => {
    insertIntoComposer(text);
    void api.patchPrompt(p.id, { used: true }).catch(() => undefined);
  };
  const rows: { key: string; run: () => void | "keep"; node: ReactNode }[] = [
    ...shownPrompts.map((p) => ({
      key: `prompt-${p.id}`,
      run: (): void | "keep" => {
        if (p.placeholders.length === 0) return usePrompt(p, p.body);
        setValues({});
        setFilling(p);
        return "keep";
      },
      node: (
        <>
          <Bookmark aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-sand-2" />
          <span className="grid min-w-0 gap-0.5">
            <span className="truncate text-base text-sand-0">
              {p.title}
              <span className="text-sand-2"> · saved prompt{p.placeholders.length ? `, ${p.placeholders.length} to fill in` : ""}</span>
            </span>
            <span className="line-clamp-1 text-caption text-sand-1">{p.body}</span>
          </span>
        </>
      ),
    })),
    ...hits.map((h) => ({
      key: `${h.kind}-${h.id}`,
      run: () => (h.kind === "forecast" ? onOpenForecast(h.id) : onOpenNotebook(h.notebook_id ?? h.id)),
      node: (
        <>
          {h.kind === "forecast" ? (
            <LineChart aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-sand-2" />
          ) : h.kind === "notebook" ? (
            <BookOpen aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-sand-2" />
          ) : (
            <MessageSquare aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-sand-2" />
          )}
          <span className="grid min-w-0 gap-0.5">
            <span className="truncate text-base text-sand-0">
              {h.title}
              {h.turn ? <span className="text-sand-2"> · {h.turn}</span> : null}
              {h.archived ? <span className="text-sand-2"> · hidden</span> : null}
            </span>
            <span className="line-clamp-2 text-caption text-sand-1">
              <Highlighted text={h.snippet} terms={terms} />
            </span>
          </span>
        </>
      ),
    })),
    ...shownActions.map((a) => ({
      key: a.id,
      run: a.run,
      node: (
        <>
          <span className="mt-0.5 shrink-0 text-sand-2">{a.icon}</span>
          <span className="flex-1 text-base text-sand-0">{a.label}</span>
          <span className="text-caption text-sand-2">{a.hint}</span>
        </>
      ),
    })),
  ];

  if (!open) return null;
  const choose = (i: number) => {
    const row = rows[i];
    if (!row) return;
    if (row.run() !== "keep") close();
  };
  return (
    <div className="fixed inset-0 z-[60] grid place-items-start justify-center bg-night-0/70 px-4 pt-[12vh]" onMouseDown={close}>
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-label="Search and commands"
        className="w-full max-w-xl overflow-hidden rounded-xl border border-sand-2/30 bg-night-1 shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        {filling ? (
          <form
            className="grid gap-3 p-4"
            onSubmit={(e) => {
              e.preventDefault();
              usePrompt(filling, fillPrompt(filling.body, values));
              close();
            }}
            onKeyDown={(e) => e.key === "Escape" && close()}
          >
            <p className="text-base font-bold text-sand-0">{filling.title}</p>
            {filling.placeholders.map((name, n) => (
              <label key={name} className="grid gap-1 text-caption text-sand-1">
                {name}
                <input
                  autoFocus={n === 0}
                  value={values[name] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [name]: e.target.value }))}
                  className="rounded-md border border-sand-2/30 bg-night-2 px-2 py-1.5 text-base text-sand-0"
                />
              </label>
            ))}
            <p className="rounded-md bg-night-2 p-2 text-caption whitespace-pre-wrap text-sand-1">{fillPrompt(filling.body, values)}</p>
            <div className="flex flex-wrap items-center gap-2">
              <button type="submit" className="rounded-md bg-ember px-3 py-1.5 text-caption font-semibold text-night-0 hover:bg-ember-strong">
                Put in the box
              </button>
              <button type="button" onClick={() => setFilling(null)} className="rounded-md px-3 py-1.5 text-caption text-sand-1 hover:bg-night-2">
                Back
              </button>
              {confirmingDelete ? (
                <span className="ml-auto flex flex-wrap items-center gap-2 text-caption text-sand-1">
                  <span>Delete “{filling.title}”? It cannot be undone.</span>
                  <button
                    type="button"
                    onClick={() => {
                      const gone = filling;
                      setDeleteError(null);
                      api
                        .deletePrompt(gone.id)
                        .then(() => {
                          setPrompts((ps) => ps.filter((x) => x.id !== gone.id));
                          setConfirmingDelete(false);
                          setFilling(null);
                        })
                        .catch((err) => setDeleteError(errorMessage(err, "Couldn't delete this prompt. Try again.")));
                    }}
                    className="rounded-md bg-bad/20 px-3 py-1.5 font-semibold text-sand-0 hover:bg-bad/30"
                  >
                    Yes, delete
                  </button>
                  <button type="button" onClick={() => setConfirmingDelete(false)} className="rounded-md px-3 py-1.5 text-sand-1 hover:bg-night-2">
                    Keep it
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmingDelete(true)}
                  className="ml-auto min-h-10 rounded-md px-3 py-1.5 text-caption text-sand-1 hover:bg-bad/15 hover:text-bad"
                >
                  Delete this prompt
                </button>
              )}
            </div>
            {deleteError && (
              <p role="alert" className="text-caption text-bad">
                {deleteError}
              </p>
            )}
          </form>
        ) : (
        <>
        <div className="flex items-center gap-2 border-b border-sand-2/20 px-3">
          <Search aria-hidden="true" className="size-4 text-sand-2" />
          <input
            ref={input}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setActive(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") close();
              else if (e.key === "ArrowDown") {
                e.preventDefault();
                setActive((i) => Math.min(rows.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActive((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                choose(active);
              }
            }}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
            aria-activedescendant={rows[active] ? `palette-${rows[active].key}` : undefined}
            aria-label="Search notebooks, questions and answers, or type a command"
            placeholder="Search notebooks, questions and answers…"
            className="h-12 flex-1 bg-transparent text-base text-sand-0 placeholder:text-sand-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ember"
          />
          <kbd className="rounded border border-sand-2/30 px-1.5 text-micro text-sand-2">Esc</kbd>
        </div>
        <ul id="palette-list" role="listbox" aria-label="Results" className="max-h-[50vh] overflow-y-auto p-1.5">
          {rows.map((r, i) => (
            // ui-lint: ignore click-on-static-element an option of the palette's listbox: focus stays in the search box (aria-activedescendant), so it needs no tab stop
            <li
              key={r.key}
              id={`palette-${r.key}`}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setActive(i)}
              onClick={() => choose(i)}
              className={cn("flex cursor-pointer items-start gap-2.5 rounded-lg px-2.5 py-2", i === active && "bg-night-2")}
            >
              {r.node}
            </li>
          ))}
          {rows.length === 0 && (
            <li className="px-3 py-6 text-center text-caption text-sand-2">{loading ? "Searching…" : "Nothing matches."}</li>
          )}
        </ul>
        <p className="border-t border-sand-2/20 px-3 py-2 text-micro text-sand-2">
          {q.trim().length >= 2 && !loading ? `${hits.length} found · ` : ""}↑ ↓ to move · Enter to open · Ctrl / for shortcuts
        </p>
        </>
        )}
      </div>
    </div>
  );
}

// The search words in a result's snippet, marked so the eye finds why it matched.
function Highlighted({ text, terms }: { text: string; terms: string[] }) {
  const words = terms.filter((t) => t.length >= 2);
  if (!words.length) return <>{text}</>;
  const escaped = words.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = text.split(new RegExp(`(${escaped.join("|")})`, "gi"));
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <mark key={i} className="rounded-sm bg-ember/20 px-0.5 text-sand-0">
            {part}
          </mark>
        ) : (
          part
        ),
      )}
    </>
  );
}
