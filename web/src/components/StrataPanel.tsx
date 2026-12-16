import { AlertCircle, CheckCircle2, Circle, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, type LlmProviderView, type SettingsView, type StrataStatus } from "../lib/api";
import { errorMessage } from "../lib/format";
import { cn } from "../lib/utils";
import { Button, Spinner } from "./ui";

const TONE: Record<StrataStatus["state"], { tone: "ok" | "bad" | "idle"; label: string }> = {
  ok: { tone: "ok", label: "Connected" },
  unauthorised: { tone: "bad", label: "Key refused" },
  down: { tone: "idle", label: "Not running" },
  error: { tone: "bad", label: "No model list" },
};

// The settings panel for Strata, the local server of the Strata desktop app. Prophet connects to the server that Strata runs
// and never starts, stops or downloads for it, so this panel shows what that server offers, the window it reports for each
// model, and whether the key in .env is accepted. The planner uses Strata's models only while it answers.
export function StrataPanel({ provider: p, onSaved }: { provider: LlmProviderView; onSaved: (v: SettingsView) => void }) {
  const [status, setStatus] = useState<StrataStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    setBusy(true);
    try {
      setStatus(await api.strataStatus());
      setError(null);
    } catch (e) {
      setError(errorMessage(e, "Could not read Strata's status. Check that Prophet is running."));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function toggleProvider() {
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.setProviderEnabled(p.name, !p.enabled));
    } catch (e) {
      setError(errorMessage(e, "Could not change Strata. Check that Prophet is running."));
    } finally {
      setBusy(false);
    }
  }

  async function toggleModel(id: string, enabled: boolean) {
    setError(null);
    try {
      onSaved(await api.setModelEnabled(id, enabled));
    } catch (e) {
      setError(errorMessage(e, "Could not change that model. Check that Prophet is running."));
    }
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid gap-0.5">
          <span className="text-base font-semibold text-sand-0">Use Strata for planning</span>
          <span className="text-caption text-sand-1">
            Strata runs its own server. Prophet connects to it; start and stop Strata in its app.
          </span>
          {error && <span className="text-caption text-bad">{error}</span>}
        </div>
        <button type="button" role="switch" aria-checked={p.enabled} aria-label="Use Strata for planning" disabled={busy}
          onClick={toggleProvider} className="inline-flex min-h-11 items-center gap-2.5 rounded-lg text-base font-semibold disabled:opacity-45">
          <span aria-hidden="true" className={cn("relative inline-flex h-6 w-11 items-center rounded-full border transition-colors", p.enabled ? "border-ember bg-ember" : "border-sand-2/60 bg-night-0")}>
            <span className={cn("ml-1 size-4 rounded-full transition-transform", p.enabled ? "translate-x-[1.125rem] bg-night-0" : "bg-sand-1")} />
          </span>
          <span className={p.enabled ? "text-sand-0" : "text-sand-1"}>{p.enabled ? "Enabled" : "Disabled"}</span>
        </button>
      </div>

      <div className="grid gap-2 rounded-lg border border-sand-2/20 bg-night-0/40 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {busy && !status ? <Spinner /> : status ? <Badge tone={TONE[status.state].tone}>{TONE[status.state].label}</Badge> : <Badge tone="idle">Unknown</Badge>}
          <Button variant="secondary" onClick={() => void refresh()} disabled={busy}>
            {busy ? <Spinner /> : <RefreshCw aria-hidden="true" className="size-4" />} Check again
          </Button>
        </div>
        {status && (
          <>
            <span className="font-mono text-micro text-sand-2" title={status.endpoint}>{status.endpoint}</span>
            <span className="text-caption text-sand-1">
              {status.key_set ? `Key set in .env (${status.key_var}); its value is not shown.` : `No key set. Add ${status.key_var} to .env.`}
            </span>
            <span className="text-caption text-sand-1">{status.reason}</span>
          </>
        )}
      </div>

      {status && status.models.length > 0 && (
        <div className="grid gap-2">
          <span className="text-caption font-semibold uppercase tracking-wide text-sand-1">Models Strata offers</span>
          <ul className="grid gap-2">
            {status.models.map((m) => {
              const id = `strata/${m.id}`;
              const row = p.models.find((x) => x.id === id);
              return (
                <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-sand-2/15 px-3 py-2">
                  <div className="grid gap-0.5">
                    <span className="font-mono text-caption text-sand-0">{m.id}</span>
                    <span className="text-micro text-sand-1">
                      {m.context_length ? `${m.context_length.toLocaleString("en-AU")} token window, reported by Strata` : "No window reported by Strata"}
                      {" · "}{m.input_modalities.join(" + ")} in
                      {m.loaded ? " · loaded" : ""}
                    </span>
                  </div>
                  {row && (
                    <label className="inline-flex items-center gap-2 text-caption text-sand-0">
                      <input type="checkbox" checked={row.enabled} onChange={(e) => void toggleModel(id, e.target.checked)}
                        className="size-4 accent-[var(--color-ember,#e07a3f)]" />
                      Use for planning
                    </label>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

function Badge({ tone, children }: { tone: "ok" | "bad" | "idle"; children: ReactNode }) {
  const Icon = tone === "ok" ? CheckCircle2 : tone === "bad" ? AlertCircle : Circle;
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-caption font-semibold", tone === "ok" ? "text-ok" : tone === "bad" ? "text-bad" : "text-sand-1")}>
      <Icon aria-hidden="true" className="size-4 shrink-0" />
      {children}
    </span>
  );
}
