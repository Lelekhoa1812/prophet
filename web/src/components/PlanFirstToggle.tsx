import { ListChecks } from "lucide-react";
import { cn } from "../lib/utils";

// Plan first: before the first tool runs, the forecast writes a plan and waits for the person to approve it or type a change.
// Off by default; it adds one planning call and a pause before the run. Kept for this browser session.
export function PlanFirstToggle({ on, onChange, disabled }: { on: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label="Plan first"
      disabled={disabled}
      title={
        disabled
          ? "Turn off quick answer to plan a forecast first."
          : on
            ? "Plan first: the forecast writes a plan and waits for your approval before it runs. Press to turn off."
            : "Press to approve a plan before the forecast runs."
      }
      onClick={() => onChange(!on)}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-caption transition-colors disabled:opacity-40",
        on ? "border-sand-0/60 bg-sand-0/10 text-sand-0" : "border-sand-2/30 text-sand-1 hover:text-sand-0",
      )}
    >
      <ListChecks aria-hidden="true" className="size-3.5" />
      {on ? "Plan first" : <span className="sr-only sm:not-sr-only">Plan first</span>}
    </button>
  );
}
