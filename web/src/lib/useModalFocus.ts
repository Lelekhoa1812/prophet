import { useEffect, useRef, type RefObject } from "react";
import { FOCUSABLE, focusReturnTarget, reachable, wrapIndex } from "./modalFocus";

// The keyboard side of a modal dialog. While `open`, focus moves once into the dialog (to `initial`, or its first control),
// Tab and Shift+Tab stay inside it, and Escape calls onClose. When it closes, focus returns to the control that opened it.
// onClose is read through a ref and is not a dependency, so a parent that passes a new callback on each render (for
// example while it polls) does not move focus again.
export function useModalFocus({
  open,
  container,
  initial,
  onClose,
}: {
  open: boolean;
  container: RefObject<HTMLElement | null>;
  initial?: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    const active = document.activeElement;
    const opener = active instanceof HTMLElement ? active : null;
    const first = container.current?.querySelector<HTMLElement>(FOCUSABLE) ?? null;
    (initial?.current ?? first)?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        closeRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const items = [...(container.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])].filter(reachable);
      const active = document.activeElement;
      // Focus on something inside the dialog that is not in the list (a scroll area, say) is left to the browser too.
      const at = items.indexOf(active as HTMLElement);
      if (at < 0 && active !== container.current && container.current?.contains(active)) return;
      const next = wrapIndex(at, items.length, e.shiftKey);
      if (next < 0) return;
      e.preventDefault();
      items[next].focus();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      focusReturnTarget(opener)?.focus();
    };
  }, [open, container, initial]);
}
