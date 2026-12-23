import { AlertTriangle, Check, CheckCheck, ChevronRight, Copy, Download, FileText, Play, RotateCcw, SkipForward } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { ForecastWatchToggle } from "./ForecastWatchPanel";
import { ImpactMapSection } from "./ImpactMapSection";
import { api, datasetFileUrl, reproBundleUrl, sessionDataUrl, type AnsweredQuestion, type ArtifactRun, type DatasetRef, type FetchedFile, type Mission, type RunNote, type RunUsage as RunUsageT, type ToolInfo } from "../lib/api";
import { errorMessage, formatDuration, plainAnswer, truncate } from "../lib/format";
import { plainGoal } from "../lib/mentions";
import { planSummary, reachWord, researchPlanOf, type ResearchPlan } from "../lib/handOver";
import { buildSteps, currentActivity, type StepView } from "../lib/steps";
import { cn, formatBytes, isCheckpoint, isWorking } from "../lib/utils";
import { Markdown } from "./Markdown";
import { SelectionActions } from "./SelectionActions";
import { MentionText } from "./MentionChip";
import { MessageActions, type Checkpoint } from "./MessageActions";
import { QuestionCard, SKIPPED } from "./QuestionCard";
import { PanelTable } from "./PanelTable";
import { BacktestWindows } from "./BacktestWindows";
import { DriftAlert } from "./DriftAlert";
import { DataQualityWarnings } from "./DataQualityWarnings";
import { useStoredForecasts } from "../lib/useStoredForecasts";
import { ImagePreview, Results, isImagePath } from "./Results";
import { AnswerFeedback } from "./AnswerFeedback";
import { FollowUps } from "./FollowUps";
import { CompareRuns } from "./CompareRuns";
import { notifyDone } from "../lib/notify";
import { announcementFor } from "../lib/announce";
import { decideSpeech, type Spoken } from "../lib/liveSpeech";
import { researchersOf } from "../lib/researchers";
import { partialHeadline, reasonDetail } from "../lib/partialAnswer";
import { readableStep } from "../lib/format";
import { BUDGET_SPENT_CAUSE, BUDGET_SPENT_HINT, budgetSpent } from "../lib/budgetChoices";
import { noteEditable, noteStatusLine } from "../lib/noteStatus";
import { noteToSave } from "../lib/runNote";
import { fetchedAsOf } from "../lib/fetchedFile";
import { snapshotAsOf } from "../lib/sourceSnapshot";
import { recordedModelOf, type SelectableModel } from "../lib/useModels";
import { useRunTime } from "../lib/useRunTime";
import { MEASURED_FALLBACK, runTimeSentence } from "../lib/runTimeEstimate";
import { costLine } from "../lib/usageCost";

// The provider's own words for a model-service stop, in plain English where the pattern is known. The raw text stays
// under "Technical detail" for whoever diagnoses it.
function providerHint(detail: string): string | null {
  const d = detail.toLowerCase();
  const hints: string[] = [];
  if (d.includes("exhausted") || d.includes("429") || d.includes("rate limit") || d.includes("quota"))
    hints.push("Every model Prophet tried was busy or out of quota.");
  if (d.includes("budget spent") || d.includes("timed out") || d.includes("timeout")) hints.push("A reply took longer than allowed.");
  if (d.includes("401") || d.includes("403") || d.includes("unauthor") || d.includes("invalid key"))
    hints.push("A model key was refused; check it in Settings.");
  return hints.length ? `${hints.join(" ")} Continuing later, or choosing another model, usually works.` : null;
}

import { Button, Card, Spinner, buttonVariants } from "./ui";

function StepIcon({ state }: { state: StepView["state"] }) {
  if (state === "running") return <Spinner className="text-ember" />;
  if (state === "failed") return <AlertTriangle aria-label="Needed a retry" className="size-4 text-bad" />;
  return <Check aria-label="Done" className="size-4 text-ok" />;
}

function StepRow({ step }: { step: StepView }) {
  const hasDetails = step.facts.length > 0 || step.code || step.output || step.error;
  return (
    <li className="grid gap-1 py-2">
      <div className="flex items-start gap-3">
        <span className="mt-1 shrink-0">
          <StepIcon state={step.state} />
        </span>
        <div className="grid min-w-0 flex-1 gap-0.5">
          <span className="text-base font-semibold text-sand-0">{step.title}</span>
          {step.note && <span className="text-caption text-sand-1 [overflow-wrap:anywhere]">{step.note}</span>}
          {step.error && step.state === "failed" && (
            <span className="text-caption text-bad [overflow-wrap:anywhere]">{truncate(step.error, 220)}</span>
          )}
          {step.followUp && <span className="text-caption text-sand-2">Not there yet: {truncate(step.followUp, 200)}</span>}
        </div>
      </div>
      {hasDetails && (
        <details className="ml-7">
          <summary className="inline-flex min-h-10 cursor-pointer items-center gap-1 text-caption text-sand-2 hover:text-sand-0 sm:min-h-0">
            <ChevronRight aria-hidden="true" className="size-3.5 transition-transform [details[open]>summary_&]:rotate-90" />
            Details
          </summary>
          <div className="mt-2 grid gap-3">
            {step.facts.length > 0 && (
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-caption">
                {step.facts.map(([k, v], n) => (
                  // A search step lists one Query and one Source fact per source, so the label alone repeats.
                  <div key={`${k}-${n}`} className="contents">
                    <dt className="text-sand-2">{k}</dt>
                    <dd className="text-sand-0 [overflow-wrap:anywhere]">{v}</dd>
                  </div>
                ))}
              </dl>
            )}
            {step.code && (
              <div className="grid gap-1">
                <span className="text-caption text-sand-2">Code that ran</span>
                <pre className="max-h-72 overflow-auto rounded-lg bg-night-0 p-3 text-caption leading-snug whitespace-pre-wrap [overflow-wrap:anywhere] text-sand-0">
                  {step.code}
                </pre>
              </div>
            )}
            {step.output && (
              <div className="grid gap-1">
                <span className="text-caption text-sand-2">What it printed</span>
                <pre className="max-h-60 overflow-auto rounded-lg bg-night-0 p-3 text-caption leading-snug whitespace-pre-wrap [overflow-wrap:anywhere] text-sand-1">
                  {truncate(step.output, 4000)}
                </pre>
              </div>
            )}
            <details>
              <summary className="inline-flex min-h-10 cursor-pointer items-center text-caption text-sand-2 hover:text-sand-0 sm:min-h-0">Full record</summary>
              <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-night-0 p-3 font-mono text-meta leading-snug whitespace-pre-wrap [overflow-wrap:anywhere] text-sand-1">
                {JSON.stringify(step.raw, null, 2)}
              </pre>
            </details>
          </div>
        </details>
      )}
    </li>
  );
}

function StepsPanel({ steps, working, startOpen }: { steps: StepView[]; working: boolean; startOpen: boolean }) {
  const [open, setOpen] = useState(startOpen);
  const [touched, setTouched] = useState(false);

  // Open while the agent works, and when a run stopped with no answer, so the finished steps stay visible.
  useEffect(() => {
    if (!touched) setOpen(startOpen);
  }, [startOpen, touched]);

  if (steps.length === 0) return null;
  const retried = steps.filter((s) => s.state === "failed").length;
  const summary = working
    ? `${steps.length} ${steps.length === 1 ? "step" : "steps"} so far`
    : `Worked in ${steps.length} ${steps.length === 1 ? "step" : "steps"}${retried ? ` · ${retried} needed a retry` : ""}`;

  return (
    <details
      open={open}
      onToggle={(e) => {
        const now = (e.currentTarget as HTMLDetailsElement).open;
        if (now !== open) {
          setTouched(true);
          setOpen(now);
        }
      }}
      className="group"
    >
      <summary className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-lg pr-3 text-caption text-sand-2 transition-colors hover:text-sand-0">
        <ChevronRight aria-hidden="true" className="size-4 transition-transform [details[open]>summary_&]:rotate-90" />
        {summary}
      </summary>
      <ol className="mt-1 ml-1.5 grid gap-0.5 border-l border-sand-2/25 pl-4" aria-label="What Prophet did">
        {steps.map((s) => (
          <StepRow key={s.key} step={s} />
        ))}
      </ol>
    </details>
  );
}

// What the agent decided the question turns on, before it started: each factor and how it reaches the outcome, and what it left
// out and why. Closed by default; the answer comes first.
function ResearchPlanPanel({ plan }: { plan: ResearchPlan }) {
  return (
    <details>
      <summary className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-lg pr-3 text-caption text-sand-2 transition-colors hover:text-sand-0">
        <ChevronRight aria-hidden="true" className="size-4 transition-transform [details[open]>summary_&]:rotate-90" />
        {planSummary(plan)}
      </summary>
      <div className="mt-1 ml-1.5 grid gap-3 border-l border-sand-2/25 pl-4">
        {plan.decision && <p className="text-caption text-sand-1 [overflow-wrap:anywhere]">{plan.decision}</p>}
        <ul aria-label="Factors to research" className="grid gap-2.5">
          {plan.factors.map((f) => (
            <li key={f.name} className="grid gap-0.5">
              <p className="text-base font-semibold text-sand-0 [overflow-wrap:anywhere]">
                {f.name}{" "}
                <span className="text-caption font-normal text-sand-2">{[f.lens, reachWord(f.order)].filter(Boolean).join(" · ")}</span>
              </p>
              {f.mechanism && <p className="text-caption text-sand-1 [overflow-wrap:anywhere]">{f.mechanism}</p>}
            </li>
          ))}
        </ul>
        {plan.set_aside.length > 0 && (
          <ul aria-label="Set aside" className="grid gap-1">
            {plan.set_aside.map((s) => (
              <li key={s.name} className="text-caption text-sand-2 [overflow-wrap:anywhere]">
                Set aside: {s.name}
                {s.why && `. ${s.why}`}
              </li>
            ))}
          </ul>
        )}
      </div>
    </details>
  );
}

// What went wrong, why, and what to do next, in that order. Never a bare status code.
// Model calls and tokens this run used (sub-agents included), as the providers reported them. Fetched once per answer.
function RunUsage({ missionId }: { missionId: string }) {
  const [usage, setUsage] = useState<RunUsageT | null>(null);
  useEffect(() => {
    let live = true;
    api
      .runUsage(missionId)
      .then((u) => live && setUsage(u))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [missionId]);
  if (!usage || usage.calls === 0) return null;
  const tokens = usage.prompt_tokens + usage.completion_tokens;
  const detail = usage.by_model
    .map((m) => `${m.model}: ${m.calls} call${m.calls === 1 ? "" : "s"}, ${(m.prompt_tokens + m.completion_tokens).toLocaleString()} tokens`)
    .join("\n");
  const cost = costLine(usage.cost);
  return (
    <>
      <span className="whitespace-nowrap tabular-nums" title={`Tokens as each provider reported them (read ${usage.prompt_tokens.toLocaleString()}, written ${usage.completion_tokens.toLocaleString()})\n${detail}`}>
        · {usage.calls} model call{usage.calls === 1 ? "" : "s"}, {compactTokens(tokens)} tokens
      </span>
      {cost && (
        <span className="whitespace-nowrap tabular-nums" title={cost.title}>
          {" "}· {cost.text}
        </span>
      )}
    </>
  );
}

function compactTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 10_000) return `${Math.round(n / 1000)}k`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

function AnswerActions({ text, seconds, missionId, html }: { text: string; seconds: number; missionId?: string; html?: () => string }) {
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  // Both forms go on the clipboard: formatted HTML for an email, a document or a chat that takes it, plain text for a field
  // that does not. Raw Markdown pasted "**" and "[[1]](https://...)" into mail and Teams; it stays in the Markdown download.
  async function copy() {
    try {
      const plain = plainAnswer(text);
      const rich = html?.();
      if (rich && typeof ClipboardItem !== "undefined" && navigator.clipboard.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/html": new Blob([rich], { type: "text/html" }),
            "text/plain": new Blob([plain], { type: "text/plain" }),
          }),
        ]);
      } else {
        await navigator.clipboard.writeText(plain);
      }
      setCopied(true);
      setCopyFailed(false);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // A browser that refuses the clipboard (no permission, an insecure page) said nothing before (gap analysis D10).
      setCopied(false);
      setCopyFailed(true);
      setTimeout(() => setCopyFailed(false), 4000);
    }
  }
  return (
    <div className="-mt-1 flex flex-wrap items-center gap-x-1 gap-y-0.5 text-caption text-sand-2">
      <button
        type="button"
        onClick={() => void copy()}
        aria-label={copied ? "Copied" : "Copy answer"}
        title={copied ? "Copied" : "Copy answer"}
        className="grid size-9 place-items-center rounded-lg transition-colors hover:bg-night-2 hover:text-sand-0"
      >
        {copied ? <Check aria-hidden="true" className="size-4 text-ok" /> : <Copy aria-hidden="true" className="size-4" />}
      </button>
      {copyFailed && (
        <span role="status" className="text-bad">
          Couldn't copy. Select the text and copy it instead.
        </span>
      )}
      {seconds >= 1 && <span className="whitespace-nowrap tabular-nums">Took {seconds < 60 ? `${Math.round(seconds)}s` : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`}</span>}
      {missionId && <RunUsage missionId={missionId} />}
    </div>
  );
}

// The recovery action follows the state. "retry" resubmits the same goal at once; "edit" puts the goal back in the
// composer so the person can change it first; "none" means the person must check the work first (outcome_unknown),
// because repeating a step that may have half-run could duplicate it.
type Problem = { what: string; why: string; next: string; action: "retry" | "edit" | "none" };

function problemFor(mission: Mission): Problem | null {
  // A checkpoint is not a problem: it has its own card with Continue and Answer now.
  if (isCheckpoint(mission.status)) return null;
  const answer = mission.answer && typeof mission.answer === "object" ? (mission.answer as Record<string, any>) : {};
  const failedEvent = [...mission.events].reverse().find((e) => e.kind === "mission.failed");
  switch (mission.status) {
    case "failed":
      return {
        what: "Prophet couldn't finish this forecast.",
        why: typeof failedEvent?.payload.error === "string" ? truncate(failedEvent.payload.error, 240) : "Something went wrong while it was working.",
        next: "Try again. If it keeps happening, rephrase the request or share your data in a different layout.",
        action: "retry",
      };
    case "stalled":
      return {
        what: "Prophet stopped because it kept getting the same result.",
        why: "More attempts on the same approach would not change the outcome.",
        next: "Add detail to the request (the column to forecast, the time range, or what the numbers mean) and try again.",
        action: "retry",
      };
    case "impossible":
      return {
        what: "This can't be done with the data available.",
        why: typeof answer.reason === "string" ? answer.reason : "The data or the request does not support a reliable forecast.",
        next: "Add more history or more detail, or change what you are asking for.",
        action: "retry",
      };
    case "cancelled":
      return {
        what: "You stopped this question.",
        why: answer.stopped
          ? "Nothing more was done after you stopped it. What it had is kept above, labelled."
          : "Nothing more was done after you stopped it. The steps above show what had finished.",
        next: "Ask it again when you are ready, or change the question.",
        action: "edit",
      };
    case "outcome_unknown":
      return {
        what: "Prophet paused because a step may not have finished.",
        why: "It cannot tell whether the last action completed, and repeating it could duplicate work.",
        next: "Check the result of that step yourself, then start a new request.",
        action: "none",
      };
    default:
      return null;
  }
}

// A part of the work ended on purpose. Every step is kept; the person decides whether Prophet keeps going with a fresh
// allowance, or writes the answer now from the evidence it already has.
// The file type shown under an attachment name: the extension in capitals, or "File" when there is none.
function fileKind(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 && dot < name.length - 1 ? name.slice(dot + 1).toUpperCase() : "File";
}

// The decisions the person has made, kept in the transcript after their question card has gone: the question, then
// the answer or the fact that it was skipped. Like the record Claude keeps once a question is answered.
function Decisions({ items }: { items: AnsweredQuestion[] }) {
  const rows = items.flatMap((item) =>
    (item.payload.questions ?? []).map((spec) => {
      const raw = item.answers[spec.header];
      const values = (Array.isArray(raw) ? raw : typeof raw === "string" ? [raw] : []).filter(Boolean);
      return { key: `${item.id}-${spec.header}`, question: spec.question, values };
    }),
  );
  if (rows.length === 0) return null;
  return (
    <ul aria-label="Your answers" className="grid gap-2">
      {rows.map((r) => {
        const skipped = r.values.length === 0 || r.values.includes(SKIPPED);
        return (
          <li key={r.key} className="grid gap-1.5 rounded-xl border border-sand-2/20 bg-night-1/60 px-4 py-3">
            <p className="text-caption text-sand-1 text-balance">{r.question}</p>
            <p className="flex items-start gap-2 text-base text-sand-0 [overflow-wrap:anywhere]">
              {skipped ? (
                <SkipForward aria-hidden="true" className="mt-1 size-4 shrink-0 text-sand-2" />
              ) : (
                <Check aria-hidden="true" className="mt-1 size-4 shrink-0 text-ok" />
              )}
              <span>{skipped ? "Skipped. Prophet will use its best judgement." : r.values.join(", ")}</span>
            </p>
          </li>
        );
      })}
    </ul>
  );
}

// Files this run fetched from open-data, web and market sources. Each shows when Prophet retrieved it. A fetched file can be
// refreshed: the refresh is a new snapshot beside the old one, so answers that used the old file keep their figures.
function FetchedFiles({ missionId, status }: { missionId: string; status: string }) {
  const [files, setFiles] = useState<FetchedFile[]>([]);
  const [fresh, setFresh] = useState<Record<string, DatasetRef & { created: number }>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.fetchedFiles(missionId).then((r) => { if (live) setFiles(r.fetched); }).catch(() => {});
    return () => { live = false; };
  }, [missionId, status]);

  if (files.length === 0) return null;

  async function refresh(f: FetchedFile) {
    setBusy(f.id);
    setError(null);
    try {
      const r = await api.refreshDataset(f.id);
      setFresh((m) => ({ ...m, [f.id]: { id: r.id, name: r.name, bytes: r.bytes, created: r.created } }));
    } catch (err) {
      setError(errorMessage(err, "Couldn't refresh this file. Try again."));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-label="Fetched files" className="grid gap-2">
      <p className="text-micro text-sand-2">Fetched from the source</p>
      <ul className="grid gap-2">
        {files.map((f) => {
          const next = fresh[f.id];
          return (
            <li key={f.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-sand-2/20 p-3">
              <FileText aria-hidden="true" className="size-4 shrink-0 text-sand-2" />
              <div className="grid min-w-0 flex-1 gap-0.5">
                <a href={datasetFileUrl(f.id)} download={f.name} className="text-base font-semibold text-sand-0 [overflow-wrap:anywhere]">
                  {f.name}
                </a>
                <span className="text-caption text-sand-2">{fetchedAsOf(f.created)}</span>
                {next && (
                  <span className="text-caption text-sand-1">
                    New snapshot: <a href={datasetFileUrl(next.id)} download={next.name} className="underline">{next.name}</a>{" "}
                    · {snapshotAsOf(next.created)}
                  </span>
                )}
              </div>
              {f.refreshable ? (
                <Button variant="secondary" onClick={() => void refresh(f)} disabled={busy !== null}>
                  {busy === f.id ? "Fetching…" : "Refresh"}
                </Button>
              ) : (
                <span className="text-caption text-sand-2">Not refreshable</span>
              )}
            </li>
          );
        })}
      </ul>
      {error && <p role="alert" className="text-micro text-ember">{error}</p>}
    </section>
  );
}

// A note the person sent to a run. While the planner has not read it, it can be edited or withdrawn (the API refuses both
// once it has been read).
function SentNote({ missionId, note, working, checkpoint, onChanged }: {
  missionId: string; note: RunNote; working: boolean; checkpoint: boolean; onChanged: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(note.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const editable = noteEditable(note, working, checkpoint);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.editRunNote(missionId, note.id, text.trim());
      setEditing(false);
      onChanged();
    } catch (err) {
      setError(errorMessage(err, "Couldn't change the note. Try again."));
    } finally {
      setBusy(false);
    }
  }

  async function withdraw() {
    setBusy(true);
    setError(null);
    try {
      await api.withdrawRunNote(missionId, note.id);
      onChanged();
    } catch (err) {
      setError(errorMessage(err, "Couldn't withdraw the note. Try again."));
      setBusy(false);
    }
  }

  return (
    <div className="grid w-full max-w-[88%] justify-items-end gap-0.5 sm:max-w-[80%]">
      {editing ? (
        <div className="grid w-full gap-2">
          <textarea
            aria-label="Edit note"
            value={text}
            maxLength={1000}
            onChange={(e) => setText(e.target.value)}
            className="w-full rounded-2xl border border-sand-2/30 bg-night-1 px-3 py-2 text-caption text-sand-0"
          />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => { setEditing(false); setText(note.text); setError(null); }} disabled={busy}>
              Cancel
            </Button>
            <Button onClick={() => void save()} disabled={busy || text.trim().length < 2}>Save</Button>
          </div>
        </div>
      ) : (
        <div className="max-w-full rounded-3xl border border-sand-2/30 px-4 py-2 text-caption text-sand-0 [overflow-wrap:anywhere] whitespace-pre-wrap">
          {note.text}
        </div>
      )}
      <span className="text-micro text-sand-2">{noteStatusLine(note, working, checkpoint)}</span>
      {editable && !editing && (
        <div className="flex gap-3">
          <button type="button" onClick={() => setEditing(true)} disabled={busy} className="text-micro text-sand-1 underline">
            Edit
          </button>
          <button type="button" onClick={() => void withdraw()} disabled={busy} className="text-micro text-sand-1 underline">
            Withdraw
          </button>
        </div>
      )}
      {error && <p role="alert" className="text-micro text-ember">{error}</p>}
    </div>
  );
}

function InterruptedCard({ mission, onChanged }: { mission: Mission; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function resume() {
    setBusy(true);
    setError(null);
    try {
      await api.resumeMission(mission.id);
      onChanged();
    } catch (err) {
      setError(errorMessage(err, "Couldn't resume. Try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card role="status" className="grid gap-3 border-sand-2/40 p-4 sm:p-5">
      <p className="text-base font-bold text-sand-0">Prophet stopped before this question finished.</p>
      <p className="text-caption text-sand-1">The app restarted while it was working. Finished steps are kept.</p>
      <p className="text-caption text-sand-0">Resume to continue from the last finished step.</p>
      {error && (
        <p role="alert" className="text-caption text-bad">
          {error}
        </p>
      )}
      <div className="pt-1">
        <Button onClick={() => void resume()} disabled={busy}>
          {busy ? <Spinner /> : <Play aria-hidden="true" className="size-4" />}
          Resume
        </Button>
      </div>
    </Card>
  );
}

function CheckpointCard({ mission, onChanged, models }: { mission: Mission; onChanged: () => void; models?: SelectableModel[] }) {
  const [busy, setBusy] = useState<"continue" | "answer" | null>(null);
  const [error, setError] = useState<string | null>(null);
  // A note for the next part: sent before Continue, read at the first planning step after it (the same channel as a note
  // sent while the run works). Pausing is when a person reviews the work, so it is when they most want to redirect it.
  const [note, setNote] = useState("");
  // The text of the note already saved by an earlier Continue attempt that failed afterwards.
  const savedNote = useRef<string | null>(null);
  const noteId = useId();
  const which = [...mission.events].reverse().find((e) => e.kind === "mission.checkpoint")?.payload.which;
  const reason = mission.outcome?.reasons.find((r) => r.which === which);
  const current = recordedModelOf(mission.budget);
  // Every cause has its own words. "model_service" used to read as the tool-call allowance, hiding a provider failure.
  const spent = budgetSpent(mission.budget_choices);
  const cause =
    spent
      ? BUDGET_SPENT_CAUSE
      : which === "max_seconds"
      ? "This part of the work used its time allowance."
      : which === "max_tool_calls"
        ? "This part of the work used its tool-call allowance."
        : which === "model_service"
          ? "The language model service failed several times in a row."
          : (reason?.user_reason ?? "This part of the work stopped at its allowance.");

  async function run(kind: "continue" | "answer", model?: string) {
    setBusy(kind);
    setError(null);
    try {
      if (kind === "continue") {
        // If Continue failed after the note was saved, the retry does not save the same note again.
        const text = noteToSave(note, savedNote.current);
        if (text) {
          await api.addRunNote(mission.id, text);
          savedNote.current = text;
        }
        await api.continueMission(mission.id, model);
        savedNote.current = null;
        setNote("");
      } else await api.answerNow(mission.id);
      onChanged();
    } catch (err) {
      setError(errorMessage(err, "Couldn't continue. Try again."));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card role="status" className="grid gap-3 border-ember/40 p-4 sm:p-5">
      <p className="text-base font-bold text-sand-0">Paused at a checkpoint</p>
      <p className="text-caption text-sand-1">
        {cause} Every step so far is kept. Continue to let Prophet keep going, or answer now with what it has found.
      </p>
      {spent && <p className="text-caption text-sand-1">{BUDGET_SPENT_HINT}</p>}
      {reason?.detail && (
        <>
          {providerHint(reason.detail) && <p className="text-caption text-sand-1">{providerHint(reason.detail)}</p>}
          <details className="text-meta text-sand-2">
            <summary className="cursor-pointer hover:text-sand-0">Technical detail</summary>
            <p className="mt-1 font-mono text-sand-1 [overflow-wrap:anywhere]">Provider said: {reason.detail}</p>
          </details>
        </>
      )}
      <label htmlFor={noteId} className="grid gap-1 text-caption text-sand-1">
        Note for the next part (optional): what to change, focus on or skip
        <textarea
          id={noteId}
          value={note}
          maxLength={1000}
          rows={2}
          disabled={busy !== null}
          onChange={(e) => setNote(e.target.value)}
          placeholder="For example: use the seasonally adjusted series, and skip the market scenarios"
          className="resize-y rounded-md border border-sand-2/30 bg-night-2 px-2 py-1.5 text-base text-sand-0 placeholder:text-sand-2"
        />
      </label>
      {error && (
        <p role="alert" className="text-caption text-bad">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <Button onClick={() => void run("continue")} disabled={busy !== null}>
          {busy === "continue" ? <Spinner /> : <Play aria-hidden="true" className="size-4" />}
          {note.trim() ? "Continue with this note" : "Continue"}
        </Button>
        <Button variant="secondary" onClick={() => void run("answer")} disabled={busy !== null}>
          {busy === "answer" ? <Spinner /> : <CheckCheck aria-hidden="true" className="size-4" />}
          Answer now
        </Button>
        {(which === "model_service" || spent) && models && models.some((m) => m.id !== current) && (
          <label className="inline-flex items-center gap-1.5 text-caption text-sand-1">
            <span className="sr-only">Continue on another model; every step so far is kept</span>
            <select
              value=""
              disabled={busy !== null}
              onChange={(e) => e.target.value && void run("continue", e.target.value)}
              className="max-w-56 rounded-md border border-sand-2/30 bg-night-1 px-2 py-1.5 text-caption text-sand-0"
            >
              <option value="">Continue with another model…</option>
              {[...new Set(models.map((m) => m.providerLabel))].map((provider) => (
                <optgroup key={provider} label={provider}>
                  {models
                    .filter((m) => m.providerLabel === provider && m.id !== current)
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                </optgroup>
              ))}
            </select>
          </label>
        )}
      </div>
    </Card>
  );
}

// The rendered answer as HTML for the clipboard: the citation cards, copy buttons and other controls are left out, and
// links keep their addresses.
function answerHtml(box: HTMLElement | null): string {
  if (!box) return "";
  const copy = box.cloneNode(true) as HTMLElement;
  copy.querySelectorAll('[role="tooltip"], button, figcaption, .sr-only').forEach((el) => el.remove());
  copy.querySelectorAll("*").forEach((el) => {
    el.removeAttribute("class");
    el.removeAttribute("style");
    el.removeAttribute("aria-describedby");
  });
  return copy.innerHTML;
}

// Notes a reader adds after the run (a rating, a flagged passage) are events too; the run's time ends at its own last event.
const READER_EVENTS = new Set(["feedback", "flag", "flag.removed"]);
function runEndedAt(events: Mission["events"], startedAt: number): number {
  for (let i = events.length - 1; i >= 0; i--) if (!READER_EVENTS.has(events[i].kind)) return events[i].ts;
  return startedAt;
}

// The follow-up drafted from flagged passages: each quoted, with what to do about them. The person edits it before sending.
function recheckRequest(quotes: string[]): string {
  const one = quotes.length === 1;
  return (
    `I flagged ${one ? "this passage" : "these passages"} of your answer as wrong. Check ${one ? "it" : "each"} against ` +
    `the sources, say what the sources actually show, and correct ${one ? "it" : "them"}:\n` +
    quotes.map((q) => `- “${q}”`).join("\n")
  );
}

export function Turn({
  mission,
  tools,
  runs,
  onAnswered,
  onRetry,
  onEdit,
  checkpoint,
  onFollowUp,
  onQuote,
  showFollowUps = true,
  models,
  onRerun,
}: {
  mission: Mission;
  tools: Record<string, ToolInfo>;
  runs: ArtifactRun[];
  onAnswered: () => void;
  // A retry or an edit keeps the files the forecast was made from, so they are not silently dropped.
  onRetry: (goal: string, datasetIds: string[]) => void;
  onEdit: (goal: string, datasets: DatasetRef[]) => void;
  // Fork and Rewind under the sent message. Without it only Copy is shown.
  checkpoint?: Checkpoint;
  // A suggested follow-up was chosen: put it in the box to edit and send. Without it no suggestions are shown.
  onFollowUp?: (text: string) => void;
  // A passage of the answer was selected and "Ask about this" pressed: put it, quoted, in the box. Without it the passage goes
  // through onFollowUp.
  onQuote?: (quote: string) => void;
  // Only the newest answer in a conversation shows suggestions.
  showFollowUps?: boolean;
  // Ask the same question again on another model, as a new run, to check how much the answer depends on the model.
  models?: SelectableModel[];
  onRerun?: (modelId: string | null) => void;
}) {
  const working = isWorking(mission.status);
  const [flagKey, setFlagKey] = useState(0);
  // Gap analysis 2026-12-11, D9: "Also asked on" refreshed on this answer's status, which never changes once it is finished, so
  // a re-run never appeared. A re-run refreshes it at once and again after the new run has been created.
  const [reruns, setReruns] = useState(0);
  const rerunAndRefresh = (modelId: string | null) => {
    onRerun?.(modelId);
    setReruns((n) => n + 1);
    window.setTimeout(() => setReruns((n) => n + 1), 3000);
  };
  const answerBox = useRef<HTMLDivElement>(null);
  const askAbout = onQuote ?? (onFollowUp ? (q: string) => onFollowUp(`About this passage of the answer: “${q}”\n\n`) : undefined);
  const steps = buildSteps(mission, tools);
  const researchPlan = researchPlanOf(mission.steps);
  const datasets = mission.datasets ?? [];
  const startedAt = mission.events[0]?.ts ?? Date.now() / 1000;
  const [now, setNow] = useState(() => Date.now() / 1000);

  useEffect(() => {
    if (!working) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, [working]);

  const elapsed = now - startedAt;
  const answer = mission.answer && typeof mission.answer === "object" ? (mission.answer as Record<string, any>) : null;
  // A quick answer that found nothing still says so in words, with what to try next: show it (it rendered blank before).
  // A stopped run keeps what it had: the draft it was writing (unchecked) or a quick answer that finished as Stop was
  // pressed (checked). Gap analysis 2026-12-11: a stop used to throw both away.
  const stopped = mission.status === "cancelled" && answer?.stopped === true && typeof answer?.answer === "string" && answer.answer.trim() !== "";
  const text =
    typeof answer?.answer === "string" &&
    (answer.status === "met" || answer.status === "partial" || (answer.mode === "quick" && mission.status === "completed") || stopped)
      ? answer.answer
      : "";
  const draft = working && !text && typeof mission.draft === "string" ? mission.draft : "";
  // The named reasons come from the API (outcome). The planner's own text is never shown as a reason.
  const reasons = mission.outcome?.reasons ?? [];
  const problem = problemFor(mission);

  // One quiet announcer for the two moments a screen reader user needs to hear: a question for them, or a finished answer.
  // The first render is skipped, so opening an old question does not announce it again.
  const [announce, setAnnounce] = useState("");
  const runTime = useRunTime();
  const forecasts = useStoredForecasts(mission.id, working);
  const seen = useRef<{ status: string; answered: boolean; writing: boolean; partial: boolean } | null>(null);
  // The last thing spoken, by either announcer, so the working line does not repeat it (see the working effect below).
  const spoken = useRef<Spoken | null>(null);
  // A partial answer is announced with its first reason. The same line is the heading at the top of the answer.
  const isPartial = answer?.status === "partial";
  const partialLine = isPartial ? partialHeadline(reasons) : null;
  useEffect(() => {
    const prev = seen.current;
    seen.current = { status: mission.status, answered: text !== "", writing: draft !== "", partial: isPartial };
    const said = announcementFor(prev, {
      status: mission.status,
      answered: text !== "",
      writing: draft !== "",
      partial: partialLine ? { text: partialLine } : null,
      stoppedKept: answer?.kept === "draft" ? "draft" : answer?.kept === "complete" ? "complete" : null,
    }, isCheckpoint);
    if (!said) return;
    setAnnounce(said.text);
    spoken.current = { text: said.text, at: Date.now() };
    if (said.notify) notifyDone(said.notify, plainGoal(mission.goal));
  }, [mission.status, text, draft, answer?.kept]);

  // The working line is spoken at most once per change and not within 20 seconds of the last thing spoken, so a run with many
  // steps is not read out step by step. The main announcer above records what it spoke, so the same moment is not said twice.
  // "Waiting for your answer" is left to the main announcer, which says it when the question arrives.
  const activity = working ? currentActivity(mission, tools) : "";
  const [workingSaid, setWorkingSaid] = useState("");
  const activityNow = useRef(activity);
  useEffect(() => {
    activityNow.current = activity;
  }, [activity]);
  useEffect(() => {
    if (!working) return;
    let timer: number | undefined;
    const check = () => {
      const line = activityNow.current;
      if (line === "Waiting for your answer") return;
      const decision = decideSpeech(spoken.current, line, Date.now());
      if (!decision) return;
      if ("say" in decision) {
        spoken.current = { text: decision.say, at: Date.now() };
        setWorkingSaid(decision.say);
      } else timer = window.setTimeout(check, decision.wait);
    };
    check();
    return () => window.clearTimeout(timer);
  }, [activity, working]);
  const researchers = working ? researchersOf(mission.events) : [];

  return (
    <article className="grid gap-5" aria-label="Question and answer">
      <div className="grid justify-items-end gap-2">
        {datasets.length > 0 && (
          <ul aria-label="Attached files" className="flex max-w-[88%] flex-wrap justify-end gap-2 sm:max-w-[80%]">
            {datasets.map((d) => (
              <li key={d.id}>
                <a
                  href={datasetFileUrl(d.id)}
                  download={d.name}
                  title={`Download ${d.name}`}
                  className="flex min-w-0 max-w-full items-center gap-2.5 rounded-2xl border border-sand-2/30 bg-night-1 py-2 pr-3.5 pl-2.5 hover:border-sand-1"
                >
                  <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-lg bg-night-2 text-sand-1">
                    <FileText className="size-4" />
                  </span>
                  <span className="grid min-w-0 gap-0.5">
                    <span className="truncate text-caption text-sand-0" title={d.name}>
                      {d.name}
                    </span>
                    <span className="text-micro text-sand-2 tabular-nums">
                      {fileKind(d.name)} · {formatBytes(d.bytes)}
                    </span>
                  </span>
                  <Download aria-hidden="true" className="size-4 shrink-0 text-sand-1" />
                </a>
              </li>
            ))}
          </ul>
        )}
        <div className="group/msg grid max-w-[88%] justify-items-end gap-0.5 sm:max-w-[80%]">
          <div className="max-w-full rounded-3xl bg-night-2 px-5 py-3 text-sand-0 [overflow-wrap:anywhere] whitespace-pre-wrap">
            <MentionText text={mission.goal} />
          </div>
          <MessageActions text={plainGoal(mission.goal)} checkpoint={checkpoint} />
          {mission.budget?.temporary === true && (
            <span className="text-micro text-sand-2">Temporary chat · not in your history; deleted 24 hours after it ends</span>
          )}
        </div>
        {(mission.notes ?? []).map((n) => (
          <SentNote
            key={n.id}
            missionId={mission.id}
            note={n}
            working={working}
            checkpoint={isCheckpoint(mission.status)}
            onChanged={onAnswered}
          />
        ))}
      </div>

      <div className="grid gap-4">
        {mission.status === "interrupted" && <InterruptedCard mission={mission} onChanged={onAnswered} />}

        {isCheckpoint(mission.status) && <CheckpointCard mission={mission} onChanged={onAnswered} models={models} />}

        {researchPlan && <ResearchPlanPanel plan={researchPlan} />}

        <StepsPanel steps={steps} working={working} startOpen={working || mission.status === "interrupted"} />

        {mission.events.some((e) => e.kind === "mission.carried") && (
          <p className="text-caption text-sand-2">Prophet was updated since this run began, so it carried on from the results already stored.</p>
        )}

        {working && (
          <div className="flex items-center gap-2.5 text-base text-sand-0">
            <Spinner className="text-ember" />
            <span>{activity}</span>
            <span className="text-sand-2 tabular-nums">{formatDuration(elapsed)}</span>
          </div>
        )}

        {researchers.length > 0 && (
          <ul aria-label="Researchers working on this" className="grid gap-1 pl-7 text-caption text-sand-1">
            {researchers.map((r) => (
              <li key={r.id} className="[overflow-wrap:anywhere]">
                <span className="text-sand-0">{r.name}</span>: {r.task}
              </li>
            ))}
          </ul>
        )}

        {working && !draft && (
          <p className="text-caption text-sand-2 tabular-nums">
            {mission.progress && mission.progress.checklist_total > 0 && (
              <>
                {mission.progress.checklist_done} of {mission.progress.checklist_total} checks done
                {mission.progress.next ? `. Next: ${readableStep(mission.progress.next)}` : ""}.{" "}
              </>
            )}
            {mission.budget?.mode === "quick"
              ? "Quick answer: one web search and a short cited reply, usually under a minute."
              : runTimeSentence(runTime, MEASURED_FALLBACK)}
          </p>
        )}

        <p className="sr-only" aria-live="polite">
          {announce}
        </p>
        <p className="sr-only" aria-live="polite">
          {workingSaid}
        </p>

        <Decisions items={mission.answered_questions ?? []} />

        {mission.questions.length > 0 && (
          <QuestionCard key={mission.questions.map((q) => q.id).join("+")} questions={mission.questions} onAnswered={onAnswered} />
        )}

        {/* The reason sits at the top of the answer, in one line; the detail is below it. Not a status region: the announcer
            above speaks it once, so a screen reader does not hear it twice. */}
        {isPartial && partialLine && (
          <Card className="grid gap-2 border-ember/40 p-4">
            <p className="text-base font-bold text-sand-0 [overflow-wrap:anywhere]">{partialLine}</p>
            {reasons.length > 0 && (
              <ul aria-label="Why this answer is partial" className="grid gap-2.5">
                {reasons.map((r) => ({ r, detail: reasonDetail(partialLine, r) })).map(({ r, detail }) => (
                  <li key={r.code} className="grid gap-1">
                    {detail.words && <p className="text-caption text-sand-1 [overflow-wrap:anywhere]">{detail.words}</p>}
                    {detail.checks.length > 0 && (
                      <ul className="grid gap-0.5 pl-4 text-caption text-sand-1 list-disc">
                        {detail.checks.map((c) => (
                          <li key={c.name}>{c.plain}</li>
                        ))}
                      </ul>
                    )}
                    {r.figures && r.figures.length > 0 && (
                      <p className="text-caption text-sand-1 [overflow-wrap:anywhere]">
                        {r.figures_label ?? "Could not be traced to the results"}: {r.figures.join(", ")}
                      </p>
                    )}
                    <p className="text-caption text-sand-0">Next: {r.next_step}</p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}

        {draft && (
          <div aria-busy="true">
            <Markdown text={draft} className="text-lead leading-[1.7]" />
            <span className="stream-caret" aria-hidden="true" />
          </div>
        )}

        {stopped && (
          <p role="note" className="rounded-md border border-ember/40 bg-ember/10 px-3 py-2 text-caption text-sand-0">
            {answer?.kept === "draft"
              ? "You stopped this before it finished. Below is what it had written so far; it was not checked and may be incomplete."
              : "You stopped this as it finished. The answer below was complete and checked before the stop."}
          </p>
        )}

        {text && (
          <SelectionActions
            onAsk={askAbout}
            onFlag={
              working
                ? undefined
                : async (quote) => {
                    await api.addFlag(mission.id, quote);
                    setFlagKey((k) => k + 1);
                  }
            }
          >
            <div ref={answerBox}>
              <Markdown text={text} className="text-lead leading-[1.7]" />
            </div>
          </SelectionActions>
        )}

        {datasets.some((d) => isImagePath(d.name)) && (
          <div className="grid gap-4">
            {datasets.filter((d) => isImagePath(d.name)).map((d) => (
              <ImagePreview key={d.id} src={datasetFileUrl(d.id)} name={d.name} />
            ))}
          </div>
        )}

        <FetchedFiles missionId={mission.id} status={mission.status} />

        <Results runs={runs} />

        {!working && <ImpactMapSection missionId={mission.id} />}

        <a className={buttonVariants({ variant: "secondary", size: "sm" })} href={sessionDataUrl(mission.id)} download>
          <Download aria-hidden="true" className="size-4" />
          Download all files
        </a>

        <PanelTable missionId={mission.id} working={working} />

        <BacktestWindows missionId={mission.id} working={working} />
        <DataQualityWarnings forecasts={forecasts} />
        {!working && forecasts.length > 0 && <ForecastWatchToggle missionId={mission.id} step={forecasts[forecasts.length - 1].step} />}
        <DriftAlert missionId={mission.id} working={working} forecasts={forecasts} />

        {!working && runs.length > 0 && (
          <p className="text-meta text-muted">
            <a className="underline underline-offset-2" href={reproBundleUrl(mission.id)} download>
              Download the reproducibility bundle
            </a>{" "}
            (code, inputs and outputs with checksums, ledger and answer; no keys or .env).
          </p>
        )}

        {text && (
          <AnswerActions
            text={text}
            missionId={mission.id}
            seconds={Math.max(0, runEndedAt(mission.events, startedAt) - startedAt)}
            html={() => answerHtml(answerBox.current)}
          />
        )}

        {text && !working && (
          <AnswerFeedback
            missionId={mission.id}
            refreshKey={flagKey}
            onRecheck={onFollowUp ? (quotes) => onFollowUp(recheckRequest(quotes)) : undefined}
            rerun={models && onRerun ? { models, current: recordedModelOf(mission.budget), onRun: rerunAndRefresh } : undefined}
          />
        )}

        {text && !working && models && (
          <CompareRuns missionId={mission.id} answer={text} model={recordedModelOf(mission.budget)} models={models} refreshKey={`${mission.status}:${reruns}`} />
        )}

        {text && !working && onFollowUp && showFollowUps && <FollowUps missionId={mission.id} onPick={onFollowUp} />}

        {problem && (
          <Card role="alert" className={cn("grid gap-2 border-bad/40 p-4")}>
            <p className="flex items-start gap-2 text-base font-bold text-sand-0">
              <AlertTriangle aria-hidden="true" className="mt-1 size-4 shrink-0 text-bad" />
              {problem.what}
            </p>
            <p className="text-caption text-sand-1">{problem.why}</p>
            <p className="text-caption text-sand-0">{problem.next}</p>
            {problem.action !== "none" && (
              <div className="pt-1">
                {problem.action === "retry" ? (
                  <Button onClick={() => onRetry(mission.goal, datasets.map((d) => d.id))}>
                    <RotateCcw aria-hidden="true" className="size-4" />
                    Try again
                  </Button>
                ) : (
                  <Button onClick={() => onEdit(mission.goal, datasets)}>
                    <RotateCcw aria-hidden="true" className="size-4" />
                    Edit and ask again
                  </Button>
                )}
              </div>
            )}
          </Card>
        )}
      </div>
    </article>
  );
}
