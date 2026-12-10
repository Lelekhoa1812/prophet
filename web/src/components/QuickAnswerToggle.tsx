import { Zap } from "lucide-react";
import { cn } from "../lib/utils";

// Switches the quick-forecast box between a full run (minutes, forecasts and checks) and a quick answer (one web search
// and one cited reply, usually under a minute). Files need a full run, so the switch is off while any are attached.
export function QuickAnswerToggle({
  on,
  onChange,
  disabled,
  filesNote,
}: {
  on: boolean;
  onChange: (on: boolean) => void;
  disabled?: boolean;
  // In a notebook: say that a quick answer does not read the notebook's files.
  filesNote?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on && !disabled}
      aria-label="Quick answer"
      disabled={disabled}
      title={
        disabled
          ? "Files need a full run"
          : on
            ? `Quick answer: one web search and a cited reply, usually under a minute${filesNote ? "; your files are not read" : ""}. Press for a full run.`
            : "Full run: forecasts and checks, several minutes. Press for a quick answer."
      }
      onClick={() => onChange(!on)}
      className={cn(
        "mr-auto inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-caption transition-colors disabled:cursor-not-allowed disabled:opacity-45",
        on && !disabled ? "border-ember bg-ember/15 text-ember" : "border-sand-2/30 text-sand-1 hover:text-sand-0",
      )}
    >
      <Zap aria-hidden="true" className="size-3.5" />
      {on && !disabled ? "Quick answer" : "Full run"}
    </button>
  );
}
