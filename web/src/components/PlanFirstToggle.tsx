import { ListChecks } from "lucide-react";
import { IconToggle } from "./ui";

// Plan first: before the first tool runs, the forecast writes a plan and waits for the person to approve it or type a change.
// Off by default; it adds one planning call and a pause before the run. Kept for this browser session.
export function PlanFirstToggle({ on, onChange, disabled }: { on: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  return (
    <IconToggle
      label="Plan first"
      tip={
        disabled
          ? "Turn off quick answer to plan a forecast first."
          : on
            ? "Plan first is on: the forecast writes a plan and waits for your approval before it runs. Press to turn off."
            : "Plan first is off. Press to approve a plan before the forecast runs."
      }
      icon={<ListChecks aria-hidden="true" className="size-4" />}
      on={on}
      disabled={disabled}
      onChange={onChange}
    />
  );
}
