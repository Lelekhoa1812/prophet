import { ShieldCheck } from "lucide-react";
import { cn } from "../lib/utils";

// Approve actions: a tool that saves something outside the answer, or sends text to a service outside this machine, waits for
// the person's approval before it runs. Off by default, so forecasts run unattended as before. Kept for this browser session.
export function ApproveActionsToggle({ on, onChange, disabled }: { on: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label="Approve actions"
      disabled={disabled}
      title={
        disabled
          ? "Turn off quick answer to approve actions."
          : on
            ? "Approve actions: a step that saves or sends something waits for your approval. Press to turn off."
            : "Press to approve each step that saves or sends something."
      }
      onClick={() => onChange(!on)}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-caption transition-colors disabled:opacity-40",
        on ? "border-sand-0/60 bg-sand-0/10 text-sand-0" : "border-sand-2/30 text-sand-1 hover:text-sand-0",
      )}
    >
      <ShieldCheck aria-hidden="true" className="size-3.5" />
      {on ? "Approve actions" : <span className="sr-only sm:not-sr-only">Approve actions</span>}
    </button>
  );
}
