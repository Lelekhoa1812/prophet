import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";

const SHORTCUTS: [string, string][] = [
  ["Ctrl K  or  ⌘ K", "Search everything and run a command"],
  ["Ctrl /  or  ⌘ /", "Show these shortcuts"],
  ["Enter", "Send the question"],
  ["Shift Enter", "New line in the question"],
  ["@", "Mention a file in the question"],
  ["/", "Pick a skill or tool for the question"],
  ["Esc", "Close a dialog or the menu"],
];

// Ctrl+/ (or Cmd+/) opens a short list of the keyboard shortcuts. The palette can open it too, through a window event.
export const OPEN_SHORTCUTS_EVENT = "prophet:shortcuts";

export function ShortcutSheet() {
  const [open, setOpen] = useState(false);
  const close = useRef<HTMLButtonElement>(null);
  const returnTo = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const show = () => {
      returnTo.current = document.activeElement as HTMLElement | null;
      setOpen(true);
    };
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "/") {
        e.preventDefault();
        setOpen((v) => {
          if (!v) returnTo.current = document.activeElement as HTMLElement | null;
          return !v;
        });
      } else if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_SHORTCUTS_EVENT, show);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_SHORTCUTS_EVENT, show);
    };
  }, []);

  useEffect(() => {
    if (open) window.setTimeout(() => close.current?.focus(), 0);
    else returnTo.current?.focus?.();
  }, [open]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[60] grid place-items-center bg-night-0/70 px-4" onMouseDown={() => setOpen(false)}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="shortcuts-title"
        className="w-full max-w-md rounded-xl border border-sand-2/30 bg-night-1 p-5 shadow-2xl"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 id="shortcuts-title" className="text-lg font-bold">
            Keyboard shortcuts
          </h2>
          <button
            ref={close}
            type="button"
            aria-label="Close"
            onClick={() => setOpen(false)}
            className="grid size-9 place-items-center rounded-lg text-sand-1 hover:bg-night-2 hover:text-sand-0"
          >
            <X aria-hidden="true" className="size-4" />
          </button>
        </div>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-base">
          {SHORTCUTS.map(([k, v]) => (
            <div key={k} className="contents">
              <dt>
                <kbd className="rounded border border-sand-2/30 px-1.5 py-0.5 text-caption text-sand-0">{k}</kbd>
              </dt>
              <dd className="text-sand-1">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}
