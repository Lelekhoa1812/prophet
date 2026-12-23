import { AlertCircle, CheckCircle2, ChevronDown, Circle, Cpu, Download, Play, RefreshCw, Search, Square, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import {
  api,
  type FitModel,
  type LlmProviderView,
  type LlmfitQuery,
  type LlmfitResult,
  type LocalJob,
  type LocalStatus,
  type SettingsView,
} from "../lib/api";
import { errorMessage } from "../lib/format";
import { countOf } from "../lib/panelText";
import { cn } from "../lib/utils";
import { Button, Spinner } from "./ui";

type Runtime = "ollama" | "vllm";
const ACTIVE = new Set(["queued", "running"]);

// The settings panel for a model server on this machine. It replaces the key list of hosted providers: install the
// runtime, start or stop its server, download models by id or from LLMFit's list, and switch models on for the planner.
export function LocalProviderPanel({ provider: p, onSaved }: { provider: LlmProviderView; onSaved: (v: SettingsView) => void }) {
  const runtime = p.name as Runtime;
  const [status, setStatus] = useState<LocalStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobs, setJobs] = useState<Record<string, LocalJob>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const refresh = useCallback(async (deep = false) => {
    try {
      const s = await api.localStatus(deep);
      setStatus(s);
      setJobs((cur) => {
        const next = { ...cur };
        // Running jobs started elsewhere (another tab, an earlier visit) are followed too.
        for (const j of s.jobs) if (ACTIVE.has(j.status) && !next[j.id]) next[j.id] = j;
        return next;
      });
      setError(null);
    } catch (e) {
      setError(errorMessage(e, "Something went wrong. Check that Prophet is running."));
    }
  }, []);

  const reloadSettings = useCallback(async () => {
    try {
      onSaved(await api.settings());
    } catch {
      /* the next open re-reads settings */
    }
  }, [onSaved]);

  useEffect(() => {
    void refresh(true);
  }, [refresh]);

  // Follow running jobs; when one ends, refresh status and the model list once.
  const activeIds = Object.values(jobs).filter((j) => ACTIVE.has(j.status)).map((j) => j.id);
  const activeKey = activeIds.join(",");
  useEffect(() => {
    if (!activeKey) return;
    const timer = window.setInterval(async () => {
      const ids = activeKey.split(",");
      const fresh = await Promise.all(ids.map((id) => api.localJob(id).catch(() => null)));
      let ended = false;
      setJobs((cur) => {
        const next = { ...cur };
        for (const j of fresh) {
          if (!j) continue;
          if (ACTIVE.has(cur[j.id]?.status ?? "") && !ACTIVE.has(j.status)) ended = true;
          next[j.id] = j;
        }
        return next;
      });
      if (ended) {
        await refresh();
        await reloadSettings();
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeKey, refresh, reloadSettings]);

  // A vLLM server that is still loading is polled until it answers.
  const starting = runtime === "vllm" && status?.runtimes.vllm.starting;
  useEffect(() => {
    if (!starting) return;
    const t = window.setInterval(() => void refresh(), 3000);
    return () => window.clearInterval(t);
  }, [starting, refresh]);

  const track = (job: LocalJob) => setJobs((cur) => ({ ...cur, [job.id]: job }));

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(label);
    setError(null);
    try {
      const out = await fn();
      if (out && typeof out === "object" && "id" in out && "key" in out) track(out as LocalJob);
      await refresh();
      await reloadSettings();
    } catch (e) {
      setError(errorMessage(e, "Something went wrong. Check that Prophet is running."));
    } finally {
      setBusy(null);
    }
  }

  const getModel = (id: string, serve = true) =>
    act(`get:${id}`, () => (runtime === "ollama" ? api.ollamaPull(id) : serve ? api.vllmServe(id) : api.vllmDownload(id)));

  if (!status) {
    return error ? (
      <p role="alert" className="text-base text-bad">{error}</p>
    ) : (
      <p role="status" className="flex items-center gap-2 text-base text-sand-1"><Spinner /> Checking this device</p>
    );
  }

  const rt = status.runtimes[runtime];
  const fit = status.runtimes.llmfit;
  const myJobs = Object.values(jobs)
    .filter((j) => j.key.includes(runtime) || j.key === "install:llmfit")
    .sort((a, b) => b.started_at - a.started_at);

  return (
    <div className="grid gap-5">
      <p className="flex items-center gap-2 text-caption text-sand-1">
        <Cpu aria-hidden="true" className="size-4 shrink-0 text-sand-2" />
        This device: <span className="font-semibold text-sand-0">{status.device.label}</span>
        <button type="button" onClick={() => void refresh(true)} className="ml-auto inline-flex min-h-9 items-center gap-1 rounded-md px-2 text-caption text-sand-1 hover:text-ember" aria-label="Check the device again">
          <RefreshCw aria-hidden="true" className="size-3.5" /> Re-check
        </button>
      </p>

      {error && (
        <p role="alert" className="flex items-start gap-2 rounded-lg border border-bad/40 bg-bad/10 px-3 py-2 text-base text-bad">
          <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" /> {error}
        </p>
      )}

      <RuntimeCard
        title={p.label}
        installed={rt.installed}
        version={rt.version}
        plan={rt.plan}
        installing={myJobs.some((j) => j.key === `install:${runtime}` && ACTIVE.has(j.status))}
        onInstall={() => act("install", () => api.localInstall(runtime))}
      >
        {rt.installed && runtime === "ollama" && (
          <OllamaServer status={status.runtimes.ollama} busy={busy} onStart={(ctx) => act("start", () => api.ollamaStart(ctx))} onStop={() => act("stop", () => api.ollamaStop())} />
        )}
        {rt.installed && runtime === "vllm" && (
          <VllmServer status={status.runtimes.vllm} busy={busy} onStop={() => act("stop", () => api.vllmStop())} />
        )}
      </RuntimeCard>

      {myJobs.length > 0 && (
        <div className="grid gap-2">
          {myJobs.slice(0, 4).map((j) => (
            <JobCard key={j.id} job={j} onCancel={() => act(`cancel:${j.id}`, () => api.localCancel(j.id))} />
          ))}
        </div>
      )}

      {rt.installed && (
        <>
          <EnableRow provider={p} onSaved={onSaved} />
          <ModelInput runtime={runtime} busy={busy} onGet={getModel} />
          <ModelList runtime={runtime} provider={p} status={status} busy={busy} onSaved={onSaved}
            onServe={(id) => getModel(id, true)}
            onDelete={(id) => act(`del:${id}`, () => (runtime === "ollama" ? api.ollamaDelete(id) : api.vllmDelete(id)))} />
        </>
      )}

      <LlmfitBrowser
        runtime={runtime}
        installed={!!fit.installed}
        version={fit.version}
        canInstall={fit.plan.runnable}
        installing={myJobs.some((j) => j.key === "install:llmfit" && ACTIVE.has(j.status))}
        onInstall={() => act("install-llmfit", () => api.localInstall("llmfit"))}
        runtimeInstalled={!!rt.installed}
        busy={busy}
        onPick={(id) => getModel(id, true)}
        jobs={myJobs}
        onDevice={new Set(runtime === "ollama" ? status.runtimes.ollama.models.map((m) => m.name.toLowerCase()) : status.runtimes.vllm.models.map((m) => m.id.toLowerCase()))}
      />
    </div>
  );
}

// -- pieces -------------------------------------------------------------------------------------------------------------

function Badge({ tone, children }: { tone: "ok" | "bad" | "idle" | "warn"; children: ReactNode }) {
  const Icon = tone === "ok" ? CheckCircle2 : tone === "bad" ? AlertCircle : Circle;
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-caption font-semibold",
      tone === "ok" ? "text-ok" : tone === "bad" ? "text-bad" : tone === "warn" ? "text-ember" : "text-sand-1")}>
      <Icon aria-hidden="true" className="size-4 shrink-0" />
      {children}
    </span>
  );
}

function Code({ children }: { children: ReactNode }) {
  return <code className="block overflow-x-auto whitespace-pre rounded-md bg-night-0 px-3 py-2 font-mono text-caption text-sand-0">{children}</code>;
}

function RuntimeCard({ title, installed, version, plan, installing, onInstall, children }: {
  title: string;
  installed: string | null;
  version: string | null;
  plan: LocalStatus["runtimes"]["ollama"]["plan"];
  installing: boolean;
  onInstall: () => void;
  children?: ReactNode;
}) {
  const [showSteps, setShowSteps] = useState(false);
  return (
    <div className="grid gap-3 rounded-xl border border-sand-2/25 bg-night-2/40 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid gap-0.5">
          <span className="text-base font-semibold text-sand-0">{title}</span>
          {installed ? (
            <Badge tone="ok">Installed{version ? ` · ${version}` : ""}</Badge>
          ) : (
            <Badge tone="idle">Not installed</Badge>
          )}
        </div>
        {!installed && plan.runnable && (
          <Button onClick={onInstall} disabled={installing}>
            {installing ? <Spinner /> : <Download aria-hidden="true" className="size-4" />}
            {installing ? "Installing" : `Install with ${plan.method}`}
          </Button>
        )}
      </div>
      {!installed && !plan.runnable && (
        <div className="grid gap-2">
          <p className="text-base text-ember">{plan.reason}</p>
          {plan.steps.map((s) => <Code key={s.command}>{s.command}</Code>)}
        </div>
      )}
      {!installed && plan.runnable && (
        <div className="grid gap-2">
          <button type="button" aria-expanded={showSteps} onClick={() => setShowSteps((o) => !o)} className="inline-flex min-h-9 items-center gap-1.5 text-caption text-sand-1 hover:text-ember">
            <ChevronDown aria-hidden="true" className={cn("size-4 transition-transform", showSteps && "rotate-180")} />
            What this runs
          </button>
          {showSteps && (
            <div className="grid gap-2">
              {plan.steps.map((s) => (
                <div key={s.command} className="grid gap-1">
                  <span className="text-caption text-sand-1">{s.label}</span>
                  <Code>{s.command}</Code>
                </div>
              ))}
              {plan.notes.map((n) => <p key={n} className="text-caption text-sand-1">{n}</p>)}
              {plan.docs && <a href={plan.docs} target="_blank" rel="noreferrer" className="text-caption text-ember underline">Install documentation</a>}
            </div>
          )}
        </div>
      )}
      {children}
    </div>
  );
}

function OllamaServer({ status, busy, onStart, onStop }: {
  status: LocalStatus["runtimes"]["ollama"];
  busy: string | null;
  onStart: (ctx: number) => void;
  onStop: () => void;
}) {
  const [ctx, setCtx] = useState(65536);
  return (
    <div className="grid gap-3 border-t border-sand-2/15 pt-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid gap-0.5">
          {status.running ? <Badge tone="ok">Server running</Badge> : <Badge tone="idle">Server stopped</Badge>}
          <span className="font-mono text-micro text-sand-2">{status.endpoint}</span>
        </div>
        {status.running ? (
          <Button variant="secondary" onClick={onStop} disabled={busy === "stop"}>
            {busy === "stop" ? <Spinner /> : <Square aria-hidden="true" className="size-4" />} Stop server
          </Button>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-caption text-sand-1">
              Context window
              <select value={ctx} onChange={(e) => setCtx(Number(e.target.value))} className="min-h-10 rounded-lg border border-sand-2/40 bg-night-0 px-2 text-base text-sand-0">
                {[8192, 16384, 32768, 65536, 131072].map((n) => <option key={n} value={n}>{(n / 1024).toFixed(0)}K tokens</option>)}
              </select>
            </label>
            <Button onClick={() => onStart(ctx)} disabled={busy === "start"}>
              {busy === "start" ? <Spinner /> : <Play aria-hidden="true" className="size-4" />} Start server
            </Button>
          </div>
        )}
      </div>
      {status.running && !status.managed && (
        <p className="text-caption text-ember">This server was started outside Prophet, so its context window is Ollama's default, which can be smaller than Prophet's prompts. Stop it there and start it here for a 64K window. Prophet's planner prompts often exceed 32K tokens.</p>
      )}
      {status.running && status.managed && status.context_length && (
        <p className="text-caption text-sand-1">Started by Prophet with a {(status.context_length / 1024).toFixed(0)}K-token context window.</p>
      )}
      {status.loaded.length > 0 && (
        <ul className="grid gap-1 text-caption text-sand-1">
          {status.loaded.map((m) => (
            <li key={m.name}>In memory: <span className="font-mono text-sand-0">{m.name}</span> · {m.vram_gb} GB on the GPU{m.context_length ? ` · ${m.context_length.toLocaleString("en-AU")} tokens` : ""}
              {m.context_length && status.context_length && m.context_length < status.context_length && (
                <span className="text-ember"> · smaller than the {(status.context_length / 1024).toFixed(0)}K requested: this model was trained for {m.context_length.toLocaleString("en-AU")} tokens, so longer prompts are cut</span>
              )}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function VllmServer({ status, busy, onStop }: { status: LocalStatus["runtimes"]["vllm"]; busy: string | null; onStop: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-sand-2/15 pt-3">
      <div className="grid gap-0.5">
        {status.running ? (
          <Badge tone="ok">Serving {status.served.join(", ")}</Badge>
        ) : status.starting ? (
          <Badge tone="warn">Loading {status.model}</Badge>
        ) : (
          <Badge tone="idle">No model served. vLLM serves one model at a time: press Serve on a model below.</Badge>
        )}
        <span className="font-mono text-micro text-sand-2">{status.endpoint}/v1{status.max_model_len ? ` · window ${status.max_model_len.toLocaleString("en-AU")} tokens` : ""}</span>
      </div>
      {(status.running || status.starting) && status.managed && (
        <Button variant="secondary" onClick={onStop} disabled={busy === "stop"}>
          {busy === "stop" ? <Spinner /> : <Square aria-hidden="true" className="size-4" />} Stop server
        </Button>
      )}
    </div>
  );
}

function JobCard({ job, onCancel }: { job: LocalJob; onCancel: () => void }) {
  const [open, setOpen] = useState(false);
  const active = ACTIVE.has(job.status);
  const pct = job.progress === null ? null : Math.round(job.progress * 100);
  const tone = job.status === "succeeded" ? "ok" : job.status === "failed" ? "bad" : job.status === "cancelled" ? "idle" : "warn";
  const logRef = useRef<HTMLPreElement>(null);
  useEffect(() => {
    if (open && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [open, job.log.length]);
  return (
    <div className="grid gap-2 rounded-lg border border-sand-2/20 p-3" aria-live="polite">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-base font-semibold text-sand-0">{job.title}</span>
        <div className="flex items-center gap-2">
          <Badge tone={tone}>
            {job.status === "running" ? "Running" : job.status === "queued" ? "Queued" : job.status === "succeeded" ? "Done" : job.status === "failed" ? "Failed" : "Stopped"}
            {` · ${formatSeconds(job.elapsed_s)}`}
          </Badge>
          {active && (
            <button type="button" onClick={onCancel} className="inline-flex min-h-9 items-center gap-1 rounded-md px-2 text-caption text-sand-1 hover:text-bad" aria-label={`Stop: ${job.title}`}>
              <X aria-hidden="true" className="size-4" /> Stop
            </button>
          )}
        </div>
      </div>
      {active && (
        <div className="grid gap-1">
          <div className="h-2 overflow-hidden rounded-full bg-night-0" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined} aria-label={job.title}>
            <div className={cn("h-full rounded-full bg-ember transition-[width] duration-500", pct === null && "w-1/3 animate-pulse")} style={pct === null ? undefined : { width: `${Math.max(2, pct)}%` }} />
          </div>
          <span className="text-caption text-sand-1 tabular-nums">{pct !== null ? `${pct}% · ` : ""}{job.detail}</span>
        </div>
      )}
      {job.error && <p className="text-caption text-bad">{job.error}</p>}
      {job.log.length > 0 && (
        <>
          <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="inline-flex min-h-10 w-fit items-center gap-1.5 text-caption text-sand-1 hover:text-ember sm:min-h-8">
            <ChevronDown aria-hidden="true" className={cn("size-4 transition-transform", open && "rotate-180")} /> Log ({job.log.length} lines)
          </button>
          {open && <pre ref={logRef} className="max-h-60 overflow-auto rounded-md bg-night-0 p-2 font-mono text-micro leading-relaxed text-sand-1">{job.log.join("\n")}</pre>}
        </>
      )}
    </div>
  );
}

function formatSeconds(s: number): string {
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${Math.round(s - m * 60)} s`;
}

function EnableRow({ provider: p, onSaved }: { provider: LlmProviderView; onSaved: (v: SettingsView) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function toggle() {
    setBusy(true);
    setErr(null);
    try {
      onSaved(await api.setProviderEnabled(p.name, !p.enabled));
    } catch (e) {
      setErr(errorMessage(e, "Something went wrong. Check that Prophet is running."));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="grid gap-0.5">
        <span className="text-base font-semibold text-sand-0">Use {p.label} for planning</span>
        <span className="text-caption text-sand-1">
          {p.ready ? `Ready: ${p.models.filter((m) => m.servable !== false).length} model(s) can answer now.` : p.enabled ? "Enabled, but not ready: start the server and get a model." : "Off. Prophet turns this on when you download or serve a model."}
        </span>
        {err && <span className="text-caption text-bad">{err}</span>}
      </div>
      <button type="button" role="switch" aria-checked={p.enabled} aria-label={`Use ${p.label} for planning`} disabled={busy} onClick={toggle}
        className="inline-flex min-h-11 items-center gap-2.5 rounded-lg text-base font-semibold disabled:opacity-45">
        <span aria-hidden="true" className={cn("relative inline-flex h-6 w-11 items-center rounded-full border transition-colors", p.enabled ? "border-ember bg-ember" : "border-sand-2/60 bg-night-0")}>
          <span className={cn("ml-1 size-4 rounded-full transition-transform", p.enabled ? "translate-x-[1.125rem] bg-night-0" : "bg-sand-1")} />
        </span>
        <span className={p.enabled ? "text-sand-0" : "text-sand-1"}>{p.enabled ? "Enabled" : "Disabled"}</span>
      </button>
    </div>
  );
}

function ModelInput({ runtime, busy, onGet }: { runtime: Runtime; busy: string | null; onGet: (id: string, serve?: boolean) => void }) {
  const id = useId();
  const [value, setValue] = useState("");
  const v = value.trim();
  const hint = runtime === "ollama"
    ? "An Ollama tag (qwen3:8b), or a GGUF repo on Hugging Face as hf.co/<user>/<repo>:<quant>."
    : "A Hugging Face repo (Qwen/Qwen3-8B, mlx-community/Qwen3-8B-4bit). On Apple silicon, MLX repos load fastest.";
  return (
    <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); if (v) onGet(v, true); }}>
      <label htmlFor={id} className="text-base font-semibold text-sand-0">Get a model by id</label>
      <p className="text-caption text-sand-1">{hint} Not sure? Pick one from LLMFit below.</p>
      <div className="flex flex-wrap gap-2">
        <input id={id} value={value} onChange={(e) => setValue(e.target.value)} spellCheck={false} autoComplete="off"
          placeholder={runtime === "ollama" ? "qwen3:8b" : "mlx-community/Qwen3-8B-4bit"}
          className="min-h-11 min-w-0 flex-1 rounded-lg border border-sand-2/40 bg-night-0 px-3 font-mono text-base text-sand-0 focus:border-ember focus:outline-none" />
        <Button type="submit" disabled={!v || busy === `get:${v}`}>
          <Download aria-hidden="true" className="size-4" /> {runtime === "ollama" ? "Download" : "Download and serve"}
        </Button>
        {runtime === "vllm" && (
          <Button type="button" variant="secondary" disabled={!v} onClick={() => onGet(v, false)}>Download only</Button>
        )}
      </div>
    </form>
  );
}

function ModelList({ runtime, provider: p, status, busy, onSaved, onServe, onDelete }: {
  runtime: Runtime;
  provider: LlmProviderView;
  status: LocalStatus;
  busy: string | null;
  onSaved: (v: SettingsView) => void;
  onServe: (runtimeId: string) => void;
  onDelete: (runtimeId: string) => void;
}) {
  const [confirm, setConfirm] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const sizes = useMemo(() => {
    const m = new Map<string, string>();
    if (runtime === "ollama") for (const x of status.runtimes.ollama.models) m.set(x.name, [x.parameter_size, x.quantization, `${x.size_gb} GB`].filter(Boolean).join(" · "));
    else for (const x of status.runtimes.vllm.models) if (x.size_gb) m.set(x.id, `${x.size_gb} GB`);
    return m;
  }, [runtime, status]);
  if (p.models.length === 0) return <p className="text-caption text-sand-1">No {p.label} models yet.</p>;
  async function toggle(id: string, enabled: boolean) {
    setErr(null);
    try {
      onSaved(await api.setModelEnabled(id, enabled));
    } catch (e) {
      setErr(errorMessage(e, "Something went wrong. Check that Prophet is running."));
    }
  }
  return (
    <div className="grid gap-2">
      <span className="text-base font-semibold text-sand-0">Models on this device</span>
      {err && <span className="text-caption text-bad">{err}</span>}
      <ul className="grid gap-2">
        {p.models.map((m) => {
          const rid = m.id.slice(runtime.length + 1);
          return (
            <li key={m.id} className="grid gap-2 rounded-lg border border-sand-2/20 p-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
              <div className="grid min-w-0 gap-0.5">
                <span className="truncate font-mono text-base text-sand-0" title={rid}>{rid}</span>
                <span className="flex flex-wrap items-center gap-x-3 text-caption text-sand-1">
                  {m.servable !== false ? <Badge tone="ok">Can answer</Badge> : <Badge tone="idle">{runtime === "vllm" ? "Downloaded, not served" : "Server stopped"}</Badge>}
                  {sizes.get(rid) && <span className="tabular-nums">{sizes.get(rid)}</span>}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="inline-flex min-h-10 items-center gap-2 text-caption text-sand-1">
                  <input type="checkbox" checked={m.enabled} onChange={(e) => void toggle(m.id, e.target.checked)} className="size-4 accent-[var(--color-ember,#e07a3f)]" />
                  Use
                </label>
                {runtime === "vllm" && m.servable === false && (
                  <Button variant="secondary" onClick={() => onServe(rid)} disabled={busy === `get:${rid}`}><Play aria-hidden="true" className="size-4" /> Serve</Button>
                )}
                {confirm === rid ? (
                  <>
                    <Button variant="secondary" onClick={() => { setConfirm(null); onDelete(rid); }} className="text-bad">Delete files</Button>
                    <Button variant="ghost" onClick={() => setConfirm(null)}>Keep</Button>
                  </>
                ) : (
                  <button type="button" onClick={() => setConfirm(rid)} aria-label={`Delete ${rid}`} className="inline-flex min-h-10 items-center rounded-md px-2 text-sand-2 hover:text-bad">
                    <Trash2 aria-hidden="true" className="size-4" />
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// -- LLMFit -------------------------------------------------------------------------------------------------------------

const USE_CASES = [
  ["", "Any use"],
  ["general", "General"],
  ["reasoning", "Reasoning"],
  ["coding", "Coding"],
  ["chat", "Chat"],
  ["multimodal", "Vision and audio"],
] as const;

const FIT_TONE: Record<string, string> = {
  Perfect: "bg-ok/15 text-ok",
  Good: "bg-ok/10 text-ok",
  Marginal: "bg-ember/15 text-ember",
};

function LlmfitBrowser({ runtime, installed, version, canInstall, installing, onInstall, runtimeInstalled, busy, onPick, jobs, onDevice }: {
  runtime: Runtime;
  installed: boolean;
  version: string | null;
  canInstall: boolean;
  installing: boolean;
  onInstall: () => void;
  runtimeInstalled: boolean;
  busy: string | null;
  onPick: (id: string) => void;
  jobs: LocalJob[];
  onDevice: Set<string>;
}) {
  const [query, setQuery] = useState<LlmfitQuery>({ use_case: "general", capability: "tool_use", known_only: true, min_fit: "good", limit: 200 });
  const [search, setSearch] = useState("");
  const [result, setResult] = useState<LlmfitResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sort, setSort] = useState<"score" | "tps" | "memory">("score");
  const [onlyRunnable, setOnlyRunnable] = useState(true);

  useEffect(() => {
    if (!installed) return;
    let live = true;
    setLoading(true);
    const t = window.setTimeout(() => {
      api.llmfit({ ...query, q: search.trim() || undefined })
        .then((r) => { if (live) { setResult(r); setErr(null); } })
        .catch((e) => { if (live) setErr(errorMessage(e, "Something went wrong. Check that Prophet is running.")); })
        .finally(() => { if (live) setLoading(false); });
    }, search ? 350 : 0);
    return () => { live = false; window.clearTimeout(t); };
  }, [installed, query, search]);

  const idFor = (m: FitModel) => (runtime === "ollama" ? m.ollama_tag : m.vllm_id);
  const rows = useMemo(() => {
    const list = (result?.models ?? []).filter((m) => !onlyRunnable || idFor(m));
    const key = (m: FitModel) => (sort === "tps" ? -(m.estimated_tps ?? 0) : sort === "memory" ? (m.memory_required_gb ?? 1e9) : -(m.score ?? 0));
    return [...list].sort((a, b) => key(a) - key(b));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result, sort, onlyRunnable, runtime]);

  const set = (patch: Partial<LlmfitQuery>) => setQuery((q) => ({ ...q, ...patch }));
  const sys = result?.system;

  return (
    <section className="grid gap-3 rounded-xl border border-sand-2/25 p-4" aria-label="Models that fit this device">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="grid gap-0.5">
          <span className="text-base font-semibold text-sand-0">Models that fit this device</span>
          <span className="text-caption text-sand-1">
            Ranked by LLMFit{version ? ` ${version}` : ""} for your memory and GPU. Click a model to download it{runtime === "vllm" ? " and serve it" : ""}; the id is resolved for {runtime === "ollama" ? "Ollama" : "vLLM"}.
          </span>
        </div>
        {!installed && canInstall && (
          <Button onClick={onInstall} disabled={installing}>
            {installing ? <Spinner /> : <Download aria-hidden="true" className="size-4" />} {installing ? "Installing LLMFit" : "Install LLMFit"}
          </Button>
        )}
      </div>

      {installed && (
        <>
          {sys && (
            <p className="text-caption text-sand-1 tabular-nums">
              LLMFit sees {sys.gpu_name ?? sys.cpu_name}{sys.total_ram_gb ? `, ${sys.total_ram_gb} GB` : ""}{sys.unified_memory ? " unified memory" : ""}{sys.available_ram_gb ? `, ${sys.available_ram_gb} GB free now` : ""}{sys.backend ? `, ${sys.backend}` : ""}.
            </p>
          )}
          <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
            <label className="relative">
              <span className="sr-only">Search models</span>
              <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-sand-2" />
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search: qwen3, llama, gemma…" spellCheck={false}
                className="min-h-11 w-full rounded-lg border border-sand-2/40 bg-night-0 pl-9 pr-3 text-base text-sand-0 focus:border-ember focus:outline-none" />
            </label>
            <select aria-label="Use case" value={query.use_case ?? ""} onChange={(e) => set({ use_case: e.target.value || undefined })}
              className="min-h-11 rounded-lg border border-sand-2/40 bg-night-0 px-2 text-base text-sand-0">
              {USE_CASES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            <select aria-label="Sort by" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}
              className="min-h-11 rounded-lg border border-sand-2/40 bg-night-0 px-2 text-base text-sand-0">
              <option value="score">Best overall</option>
              <option value="tps">Fastest</option>
              <option value="memory">Smallest</option>
            </select>
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            <Check label="Tool use (needed by the planner)" checked={query.capability === "tool_use"} onChange={(c) => set({ capability: c ? "tool_use" : undefined })} />
            <Check label="Well-known publishers only" checked={!!query.known_only} onChange={(c) => set({ known_only: c })} />
            <Check label="Comfortable fit only" checked={query.min_fit === "good"} onChange={(c) => set({ min_fit: c ? "good" : "marginal" })} />
            <Check label={`Has a ${runtime === "ollama" ? "Ollama" : "vLLM"} build`} checked={onlyRunnable} onChange={setOnlyRunnable} />
          </div>

          {err && <p role="alert" className="text-base text-bad">{err}</p>}
          {loading && !result && <p role="status" className="flex items-center gap-2 text-base text-sand-1"><Spinner /> Asking LLMFit</p>}
          {result && (
            <p className="text-caption text-sand-2 tabular-nums" aria-live="polite">
              {rows.length} of {countOf(result.models.length, "model", "models")}{loading ? " · updating" : ""} · <span className="font-mono">{result.command}</span>
            </p>
          )}
          <ul className="grid max-h-[28rem] gap-2 overflow-y-auto pr-1">
            {rows.map((m) => (
              <FitRow key={m.name} m={m} id={idFor(m)} runtime={runtime} disabled={!runtimeInstalled}
                have={!!idFor(m) && (onDevice.has((idFor(m) as string).toLowerCase()) || onDevice.has(`${(idFor(m) as string).toLowerCase()}:latest`))}
                pending={busy === `get:${idFor(m)}` || jobs.some((j) => ACTIVE.has(j.status) && !!idFor(m) && j.key.includes(idFor(m) as string))}
                onPick={onPick} />
            ))}
          </ul>
          {result && rows.length === 0 && <p className="text-base text-sand-1">Nothing matches. Loosen a filter or search for another family.</p>}
        </>
      )}
      {!installed && !canInstall && <p className="text-base text-sand-1">LLMFit cannot be installed automatically here; see github.com/AlexsJones/llmfit.</p>}
    </section>
  );
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (c: boolean) => void }) {
  return (
    <label className="inline-flex min-h-9 items-center gap-2 text-caption text-sand-1">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="size-4" />
      {label}
    </label>
  );
}

function Meter({ value, label }: { value: number; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5" title={`${label}: ${Math.round(value)} of 100`}>
      <span className="h-1.5 w-12 overflow-hidden rounded-full bg-night-0"><span className="block h-full rounded-full bg-ember" style={{ width: `${Math.min(100, value)}%` }} /></span>
      <span className="tabular-nums">{Math.round(value)}</span>
    </span>
  );
}

function FitRow({ m, id, runtime, disabled, pending, have, onPick }: {
  have: boolean;
  m: FitModel;
  id: string | null;
  runtime: Runtime;
  disabled: boolean;
  pending: boolean;
  onPick: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const why = runtime === "vllm" ? m.vllm_note : "No GGUF build is known for Ollama";
  return (
    <li className="grid gap-2 rounded-lg border border-sand-2/20 p-3 hover:border-sand-2/50">
      <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
        <div className="grid min-w-0 gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-base font-semibold text-sand-0" title={m.name}>{m.name.split("/").pop()}</span>
            <span className={cn("rounded-full px-2 py-0.5 text-micro font-semibold", FIT_TONE[m.fit] ?? "bg-night-2 text-sand-1")}>{m.fit} fit</span>
            {m.is_moe && <span className="rounded-full bg-night-2 px-2 py-0.5 text-micro text-sand-1">MoE</span>}
            {m.capabilities.includes("tool_use") && <span className="rounded-full bg-night-2 px-2 py-0.5 text-micro text-sand-1">Tool use</span>}
          </div>
          <span className="text-caption text-sand-2">{m.publisher}{m.parameter_count ? ` · ${m.parameter_count} parameters` : ""}{m.category ? ` · ${m.category}` : ""}</span>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-caption text-sand-1 sm:grid-cols-4">
            <div><dt className="text-micro text-sand-2">Score</dt><dd><Meter value={m.score ?? 0} label="LLMFit score" /></dd></div>
            <div><dt className="text-micro text-sand-2">Speed (estimate)</dt><dd className="tabular-nums">{m.estimated_tps ? `${Math.round(m.estimated_tps)} tokens/s` : "?"}</dd></div>
            <div><dt className="text-micro text-sand-2">Memory needed</dt><dd className="tabular-nums">{m.memory_required_gb ? `${m.memory_required_gb.toFixed(1)} of ${m.memory_available_gb?.toFixed(0) ?? "?"} GB` : "?"}</dd></div>
            <div><dt className="text-micro text-sand-2">Context</dt><dd className="tabular-nums">{m.context_length ? `${Math.round(m.context_length / 1024)}K tokens` : "?"}</dd></div>
          </dl>
          {id ? (
            <span className="truncate font-mono text-micro text-sand-2" title={id}>{runtime === "ollama" ? "ollama pull " : "vllm serve "}{id}</span>
          ) : (
            <span className="text-micro text-sand-2">{why}</span>
          )}
        </div>
        {have ? (
          <span className="inline-flex min-h-11 items-center gap-1.5 text-caption font-semibold text-ok"><CheckCircle2 aria-hidden="true" className="size-4" /> On this device</span>
        ) : (
        <Button onClick={() => id && onPick(id)} disabled={!id || disabled || pending} title={disabled ? `Install ${runtime === "ollama" ? "Ollama" : "vLLM"} first` : id ? undefined : why ?? undefined}>
          {pending ? <Spinner /> : <Download aria-hidden="true" className="size-4" />}
          {pending ? "Working" : runtime === "ollama" ? "Download" : "Download and serve"}
        </Button>
        )}
      </div>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="inline-flex min-h-10 w-fit items-center gap-1.5 text-micro text-sand-2 hover:text-ember sm:min-h-8">
        <ChevronDown aria-hidden="true" className={cn("size-3.5 transition-transform", open && "rotate-180")} /> Why this score
      </button>
      {open && (
        <div className="grid gap-1 text-caption text-sand-1">
          <span className="flex flex-wrap gap-x-4 gap-y-1">
            {Object.entries(m.score_parts).map(([k, v]) => <span key={k} className="inline-flex items-center gap-1.5 capitalize">{k} <Meter value={v} label={k} /></span>)}
          </span>
          {m.best_quant && <span>Best quantisation for this device: {m.best_quant}{m.run_mode ? ` · runs on ${m.run_mode}` : ""}{m.runtime ? ` · LLMFit would use ${m.runtime}` : ""}</span>}
          {m.notes.map((n) => <span key={n}>{n}</span>)}
        </div>
      )}
    </li>
  );
}
