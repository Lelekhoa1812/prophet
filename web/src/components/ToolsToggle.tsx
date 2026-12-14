import { useEffect, useId, useState } from "react";
import { Wrench } from "lucide-react";
import type { ToolInfo } from "../lib/api";
import { loadTools } from "../lib/catalog";
import { offToolsLabel } from "../lib/offTools";
import { cn } from "../lib/utils";

// Turn tools off for the next forecast. A turned-off tool is refused if the run tries it, and the planner is not offered it.
// Agent-only tools are not listed: a person cannot choose them.
export function ToolsToggle({
  off,
  onChange,
  disabled,
}: {
  off: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [tools, setTools] = useState<ToolInfo[] | null>(null);
  const [failed, setFailed] = useState(false);
  const panelId = useId();

  useEffect(() => {
    if (!open || tools || failed) return;
    loadTools().then(setTools, () => setFailed(true));
  }, [open, tools, failed]);

  const listed = (tools ?? []).filter((t) => t.visibility !== "agent");
  const toggle = (name: string, on: boolean) => {
    onChange(on ? [...off, name].sort() : off.filter((n) => n !== name));
  };

  return (
    <div className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        disabled={disabled}
        title={disabled ? "Turn off quick answer to choose tools for a forecast." : "Choose tools this forecast may not use."}
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-caption transition-colors disabled:opacity-40",
          off.length > 0 ? "border-ember/60 text-sand-0" : "border-sand-2/30 text-sand-1 hover:text-sand-0",
        )}
      >
        <Wrench aria-hidden="true" className="size-3.5" />
        {offToolsLabel(off.length)}
      </button>
      {open && (
        <div
          id={panelId}
          className="absolute bottom-full left-0 z-20 mb-2 grid max-h-80 w-72 gap-2 overflow-y-auto rounded-lg border border-sand-2/30 bg-night-1 p-3 shadow-lg"
        >
          {failed && <p className="text-sm text-sand-2">The tool list could not be loaded.</p>}
          {!failed && tools === null && <p className="text-sm text-sand-2">Loading tools…</p>}
          {listed.map((t) => (
            <label key={t.name} className="flex items-start gap-2 text-sm text-sand-0">
              <input
                type="checkbox"
                className="mt-1"
                checked={!off.includes(t.name)}
                onChange={(e) => toggle(t.name, !e.target.checked)}
              />
              <span className="grid">
                <span>{t.title || t.name}</span>
                <span className="line-clamp-2 text-caption text-sand-2">{t.summary || t.description}</span>
              </span>
            </label>
          ))}
          <p className="text-caption text-sand-2">
            Turning off a tool can leave the answer without the figures it provides.
          </p>
        </div>
      )}
    </div>
  );
}
