import { Workflow, Zap } from "lucide-react";
import { IconToggle } from "./ui";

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
  const quick = on && !disabled;
  return (
    <IconToggle
      label="Quick answer"
      tip={
        disabled
          ? "Files need a full run."
          : quick
            ? `Quick answer: one web search and a cited reply, usually under a minute${filesNote ? "; your files are not read" : ""}. Press for a full run.`
            : "Full run: forecasts and checks, several minutes. Press for a quick answer."
      }
      icon={quick ? <Zap aria-hidden="true" className="size-4" /> : <Workflow aria-hidden="true" className="size-4" />}
      on={quick}
      disabled={disabled}
      onChange={onChange}
      className="mr-auto"
    />
  );
}
