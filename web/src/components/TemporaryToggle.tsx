import { EyeOff } from "lucide-react";
import { cn } from "../lib/utils";

// Starts the next quick forecast as a temporary chat: not kept in the history or found by search, and deleted 24 hours
// after it ends. Like a private window. The switch lasts for this browser session only.
export function TemporaryToggle({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label="Temporary chat"
      title={on ? "Temporary chat: not kept in your history or search, deleted 24 hours after it ends. Press to keep chats." : "Press for a temporary chat that is not kept."}
      onClick={() => onChange(!on)}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-caption transition-colors",
        on ? "border-sand-0/60 bg-sand-0/10 text-sand-0" : "border-sand-2/30 text-sand-1 hover:text-sand-0",
      )}
    >
      <EyeOff aria-hidden="true" className="size-3.5" />
      {on ? "Temporary" : <span className="sr-only sm:not-sr-only">Temporary</span>}
    </button>
  );
}
