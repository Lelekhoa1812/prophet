import { Flag, MessageSquareQuote } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { errorMessage } from "../lib/format";
import { cn } from "../lib/utils";

const MAX_QUOTE = 400;

type Picked = { text: string; x: number; y: number };

// Select text in an answer to act on that passage: ask about it (the passage is quoted into the question box) or flag it as
// wrong (stored against the answer with the passage, so a rating can say which part was wrong). Works with the keyboard too:
// a selection made with Shift and the arrow keys shows the same toolbar, Tab reaches it, Escape closes it.
export function SelectionActions({
  children,
  onAsk,
  onFlag,
}: {
  children: ReactNode;
  onAsk?: (quote: string) => void;
  onFlag?: (quote: string) => Promise<void> | void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [status, setStatus] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const update = () => {
      const s = window.getSelection();
      const root = box.current;
      if (!s || s.isCollapsed || s.rangeCount === 0 || !root) return setPicked(null);
      const range = s.getRangeAt(0);
      if (!root.contains(range.commonAncestorContainer)) return setPicked(null);
      const text = s.toString().replace(/\s+/g, " ").trim();
      if (text.length < 2) return setPicked(null);
      const r = range.getBoundingClientRect();
      const b = root.getBoundingClientRect();
      const x = Math.min(Math.max(r.left - b.left + r.width / 2, 90), Math.max(b.width - 90, 90));
      setPicked({ text: text.length > MAX_QUOTE ? `${text.slice(0, MAX_QUOTE - 1)}…` : text, x, y: r.top - b.top });
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPicked(null);
    };
    document.addEventListener("selectionchange", update);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("selectionchange", update);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  useEffect(() => {
    if (!status) return;
    const t = window.setTimeout(() => setStatus(""), 4000);
    return () => window.clearTimeout(t);
  }, [status]);

  const clear = () => {
    window.getSelection()?.removeAllRanges();
    setPicked(null);
  };

  return (
    <div ref={box} className="relative">
      {children}
      {picked && (onAsk || onFlag) && (
        <div
          role="toolbar"
          aria-label="Selected passage"
          className={cn(
            "absolute z-20 flex -translate-x-1/2 -translate-y-full items-center gap-1 rounded-md border border-sand-2/30",
            "bg-night-2 p-1 shadow-lg",
          )}
          style={{ left: picked.x, top: Math.max(picked.y - 6, 0) }}
          // Keep the selection while a button is pressed.
          onMouseDown={(e) => e.preventDefault()}
        >
          {onAsk && (
            <button
              type="button"
              className="flex items-center gap-1.5 whitespace-nowrap rounded px-2 py-1 text-caption text-sand-0 hover:bg-sand-2/15 focus-visible:outline-2 focus-visible:outline-ember"
              onClick={() => {
                onAsk(picked.text);
                clear();
              }}
            >
              <MessageSquareQuote aria-hidden="true" className="size-3.5" />
              Ask about this
            </button>
          )}
          {onFlag && (
            <button
              type="button"
              className="flex items-center gap-1.5 whitespace-nowrap rounded px-2 py-1 text-caption text-sand-0 hover:bg-sand-2/15 focus-visible:outline-2 focus-visible:outline-ember"
              onClick={async () => {
                const quote = picked.text;
                clear();
                try {
                  await onFlag(quote);
                  setFailed(false);
                  setStatus("Passage flagged as wrong");
                } catch (err) {
                  // Shown on screen, with the server's reason (for example a selection that crosses a citation), not only to
                  // screen readers (gap analysis 2026-12-11, D6).
                  setFailed(true);
                  setStatus(errorMessage(err, "Couldn't flag the passage. Try again."));
                }
              }}
            >
              <Flag aria-hidden="true" className="size-3.5" />
              Flag as wrong
            </button>
          )}
        </div>
      )}
      <p role="status" aria-live="polite" className={failed && status ? "mt-1 text-caption text-bad" : "sr-only"}>
        {status}
      </p>
    </div>
  );
}
