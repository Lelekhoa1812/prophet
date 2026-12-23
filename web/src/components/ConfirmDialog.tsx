import { X } from "lucide-react";
import { useId, useRef, type ReactNode } from "react";
import { useModalFocus } from "../lib/useModalFocus";
import { Button, IconButton } from "./ui";

// The console's own confirmation for an action the person may not want. Focus moves to Cancel when it opens, Escape cancels,
// and nothing changes until the confirm button is pressed. Used where the browser's own confirm box was.
export function ConfirmDialog({
  heading,
  children,
  confirmLabel,
  icon,
  onCancel,
  onConfirm,
}: {
  heading: string;
  children: ReactNode;
  confirmLabel: string;
  icon?: ReactNode;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const headingId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  useModalFocus({ open: true, container: dialog, initial: cancel, onClose: onCancel });

  return (
    <div className="fixed inset-0 z-[60] grid place-items-center bg-black/60 p-4">
      <div ref={dialog} role="alertdialog" aria-modal="true" aria-labelledby={headingId} className="grid w-full max-w-sm gap-4 rounded-xl border border-sand-2/30 bg-night-1 p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <h3 id={headingId} className="text-base font-semibold text-sand-0 [overflow-wrap:anywhere]">
            {heading}
          </h3>
          <IconButton label="Close" icon={<X aria-hidden="true" className="size-4" />} onClick={onCancel} className="size-10 sm:size-8" />
        </div>
        <div className="text-caption text-sand-1">{children}</div>
        <div className="flex justify-end gap-2">
          <Button ref={cancel} variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
          <button
            type="button"
            onClick={onConfirm}
            className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-bad px-4 text-base font-semibold text-night-0 hover:brightness-110"
          >
            {icon}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
