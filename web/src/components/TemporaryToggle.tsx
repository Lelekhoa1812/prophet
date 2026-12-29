import { EyeOff } from "lucide-react";
import { IconToggle } from "./ui";

// Starts the next quick forecast as a temporary chat: not kept in the history or found by search, and deleted 24 hours
// after it ends. Like a private window. The switch lasts for this browser session only.
export function TemporaryToggle({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <IconToggle
      label="Temporary chat"
      tip={
        on
          ? "Temporary chat is on: not kept in your history or search, deleted 24 hours after it ends. Press to keep chats."
          : "Temporary chat is off. Press for a chat that is not kept."
      }
      icon={<EyeOff aria-hidden="true" className="size-4" />}
      on={on}
      onChange={onChange}
    />
  );
}
