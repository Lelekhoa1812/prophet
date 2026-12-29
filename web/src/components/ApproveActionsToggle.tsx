import { ShieldCheck } from "lucide-react";
import { IconToggle } from "./ui";

// Approve actions: in a notebook, a step that saves a table or sends text to a service outside this machine waits for
// the person's approval before it runs. Off by default, so forecasts run unattended as before. Kept for this browser session.
export function ApproveActionsToggle({ on, onChange, disabled }: { on: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  return (
    <IconToggle
      label="Approve actions"
      tip={
        disabled
          ? "Turn off quick answer to approve actions."
          : on
            ? "Approve actions is on: a step that saves a table to this notebook or sends text outside this machine waits for your approval. Press to turn off."
            : "Approve actions is off. Press to approve each step that saves a table to this notebook or sends text outside this machine."
      }
      icon={<ShieldCheck aria-hidden="true" className="size-4" />}
      on={on}
      disabled={disabled}
      onChange={onChange}
    />
  );
}
