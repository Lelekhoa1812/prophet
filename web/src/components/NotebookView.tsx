import { AlertCircle, CheckCircle2, Download, FileSpreadsheet, FileText, ListPlus, SlidersHorizontal, Upload, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import { api, ApiError, datasetFileUrl, notebookDataUrl, notebookMarkdownUrl, type RewindResult, type Source, type ToolInfo } from "../lib/api";
import { clearDraft, offerDraft, peekDraft } from "../lib/checkpoint";
import { sideTask } from "../lib/commands";
import { errorMessage } from "../lib/format";
import { workingBlockReason } from "../lib/queueBlock";
import { localStore, readFrom, removeFrom, sessionStore, writeTo } from "../lib/storage";
import { draftKey as composerDraftKey } from "../lib/composerDraft";
import { stopNote, stopReply } from "../lib/stopNote";
import { rowsLabel } from "../lib/panelText";
import { SKILLS } from "../lib/skills";
import { useNotebook } from "../lib/useNotebook";
import type { SelectableModel } from "../lib/useModels";
import { useUploads } from "../lib/useUploads";
import { cn, isCheckpoint, isWorking } from "../lib/utils";
import { Composer } from "./Composer";
import { ComposerControls } from "./ComposerControls";
import { NotebookTurn } from "./NotebookTurn";
import { ApproveActionsToggle } from "./ApproveActionsToggle";
import { PlanFirstToggle } from "./PlanFirstToggle";
import { QuickAnswerToggle } from "./QuickAnswerToggle";
import { plainGoal } from "../lib/mentions";
import { askNotifyPermission } from "../lib/notify";
import { onInsert } from "../lib/insert";
import { ImagePreview, isImagePath } from "./Results";
import { InstructionsPanel } from "./InstructionsPanel";
import { SharingPanel } from "./SharingPanel";
import { SourcesPanel } from "./SourcesPanel";
import { SideRequests } from "./SideRequests";
import { IconButton, IconLink, Spinner } from "./ui";

export const THREAD_SCROLL_ID = "thread-scroll";

// Starting points once a file is ready. They only fill the message box; the person can edit before sending.
const STARTERS = [
  "Give me an overview of this data",
  "What stands out or looks unusual?",
  "Forecast the next period and show the range",
];

function chipState(s: Source): { icon: ReactNode; text: string; tone: string } {
  const rows = s.card?.sheets.reduce((sum, sh) => sum + sh.rows, 0) ?? 0;
  switch (s.status) {
    case "profiling":
      return { icon: <Spinner />, text: "Checking", tone: "text-sand-1" };
    case "ready":
      return { icon: <CheckCircle2 aria-hidden="true" className="size-4" />, text: rowsLabel(rows), tone: "text-ok" };
    case "needs_attention":
      return { icon: <AlertCircle aria-hidden="true" className="size-4" />, text: "Needs attention", tone: "text-ember" };
    default:
      return { icon: <AlertCircle aria-hidden="true" className="size-4" />, text: "Couldn't read", tone: "text-bad" };
  }
}

// A notebook: its files as chips at the top, its questions as a thread, and one message box pinned below. The message box
// is the same one a quick forecast uses, with the same model switcher and usage meter; the model chosen there is sent
// with each question.
export function NotebookView({
  notebookId,
  offlineReason = null,
  tools,
  onChanged,
  onError,
  onNotice,
  models,
  catalogStatus,
  model,
  onSelectModel,
  onRecordedModel,
  onOpenSettings,
  onOpenNotebook,
}: {
  notebookId: string;
  tools: Record<string, ToolInfo>;
  onChanged: () => void;
  onError: (message: string) => void;
  // Says what a Stop press found, when there is nothing to stop. Optional: without it the line is not shown.
  onNotice?: (message: string) => void;
  models: SelectableModel[];
  catalogStatus: "loading" | "ready" | "error";
  model: SelectableModel | null;
  onSelectModel: (id: string) => void;
  // Reports the model this notebook's latest question used, so the composer shows this notebook's own model.
  onRecordedModel: (recorded: { notebookId: string; modelId: string | null | undefined; fresh?: boolean }) => void;
  // Given while the browser is offline: Send is blocked with this reason.
  offlineReason?: string | null;
  onOpenSettings: () => void;
  // Opens another notebook, with the text a fork offers back in its message box.
  onOpenNotebook: (id: string, prefill: string) => void;
}) {
  const { notebook, error, refresh } = useNotebook(notebookId);
  const [stopping, setStopping] = useState(false);
  // The turn the API accepted a stop for while it was still running ("cancelling"): the note stays until the run ends.
  const [stopAsked, setStopAsked] = useState<string | null>(null);
  const [manage, setManage] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [draft, setDraft] = useState<string | undefined>(undefined);
  // The latest rewind, while it can still be undone: until the next question is sent.
  const [rewound, setRewound] = useState<RewindResult | null>(null);
  // True while a question is being sent, so the send button cannot fire a second copy of the same question.
  const [sending, setSending] = useState(false);
  const [sideNonce, setSideNonce] = useState(0);
  const sideRequest = useRef<{ signature: string; key: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const turnCount = notebook?.turns.length ?? 0;
  // The hook clears the old notebook one render late, so a notebook of another id is not this one's.
  const loaded = notebook?.id === notebookId;

  const changed = useCallback(() => {
    refresh();
    onChanged();
  }, [refresh, onChanged]);
  const uploads = useUploads(notebookId, changed);

  // Follow the newest question down the page.
  useEffect(() => {
    const el = document.getElementById(THREAD_SCROLL_ID);
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
    el?.scrollTo({ top: el.scrollHeight, behavior: reduceMotion ? "auto" : "smooth" });
  }, [turnCount]);

  // The newest question that recorded a model is the one this notebook is using. A notebook with questions but no
  // recorded model used the default chain (null). Undefined means it has no questions yet, or is still loading.
  const recordedModelId =
    notebook && loaded && notebook.turns.length > 0 ? ([...notebook.turns].reverse().find((t) => t.model)?.model ?? null) : undefined;
  useEffect(() => {
    onRecordedModel({ notebookId, modelId: recordedModelId, fresh: loaded && turnCount === 0 });
  }, [notebookId, recordedModelId, onRecordedModel, loaded, turnCount]);

  // A notebook opened by a fork starts with the forked message in the box.
  useEffect(() => {
    setDraft(peekDraft(notebookId));
    setManage(false);
    setRewound(null);
  }, [notebookId]);

  // Quick answer (one web search and a cited reply; the notebook's files are not read). Shared with the quick-forecast box.
  const [quickAnswer, setQuickAnswerState] = useState(() => readFrom(localStore, "prophet.quickAnswer") === "1");
  const setQuickAnswer = (on: boolean) => {
    setQuickAnswerState(on);
    writeTo(localStore, "prophet.quickAnswer", on ? "1" : "0");
  };
  // Same session choice as the quick-forecast box: a save or send waits for the person.
  const [approveActions, setApproveActionsState] = useState(() => readFrom(sessionStore, "prophet.approveActions") === "1");
  const setApproveActions = (on: boolean) => {
    setApproveActionsState(on);
    writeTo(sessionStore, "prophet.approveActions", on ? "1" : "0");
  };
  const [planFirst, setPlanFirstState] = useState(() => readFrom(sessionStore, "prophet.planFirst") === "1");
  const setPlanFirst = (on: boolean) => {
    setPlanFirstState(on);
    writeTo(sessionStore, "prophet.planFirst", on ? "1" : "0");
  };

  // A saved prompt chosen in the palette goes into this notebook's box.
  useEffect(() => onInsert((text) => setDraft(text)), []);

  // One question queued while Prophet works. It is sent when the run answers; if the run stops short, asks a question or
  // fails, it waits here with Send now and Remove, so nothing goes out on top of a run that went wrong. While a full run
  // works, "Tell Prophet now" sends it to that run as a note instead, read at the run's next step.
  // Kept in the browser per notebook, so a reload or a switch to another notebook does not lose it.
  const queueKey = `prophet.queued.${notebookId}`;
  const [queued, setQueuedState] = useState<string | null>(() => readFrom(localStore, queueKey));
  const setQueued = (text: string | null) => {
    setQueuedState(text);
    if (text === null) removeFrom(localStore, queueKey);
    else writeTo(localStore, queueKey, text);
  };
  useEffect(() => setQueuedState(readFrom(localStore, `prophet.queued.${notebookId}`)), [notebookId]);
  // Another tab with this notebook open shares the queue: its change shows here, so both tabs agree on what is queued.
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === queueKey) setQueuedState(e.newValue);
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [queueKey]);
  const lastStatus = notebook?.turns[notebook.turns.length - 1]?.status ?? null;
  // The sidebar shows this notebook's status too, so it is reloaded when the status changes.
  useEffect(() => {
    if (lastStatus !== null) onChanged();
  }, [lastStatus, onChanged]);
  useEffect(() => {
    if (queued === null || lastStatus !== "completed" || sending) return;
    const text = queued;
    // Gap analysis 2026-12-11, D7: every open tab sent the queued question, making duplicate turns. The tab that still finds
    // it in storage takes it; a tab that finds it gone or changed sends nothing.
    if (readFrom(localStore, queueKey) !== text) {
      setQueuedState(readFrom(localStore, queueKey));
      return;
    }
    setQueued(null);
    void send(text).catch((err) => {
      // A 409 means a turn is already running (another tab sent one): the question is not put back to be sent twice.
      if (err instanceof ApiError && err.status === 409) {
        onError("Another question started first, so your queued question was not sent. Ask it again when that run answers.");
        return;
      }
      setQueued(text);
      onError(errorMessage(err, "Couldn't send your queued question. Try again."));
    });
    // send is recreated each render; the status change is what should trigger this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queued, lastStatus, sending]);

  if (!notebook) {
    return (
      <p role="status" className="flex items-center gap-2 px-6 py-8 text-base text-sand-1">
        {error ? <span className="text-bad">{error}</span> : <><Spinner /> Opening notebook</>}
      </p>
    );
  }

  const pollError = error;

  const last = notebook.turns[notebook.turns.length - 1] ?? null;
  const working = last !== null && isWorking(last.status);
  const waiting = last?.status === "waiting_user";
  const paused = last !== null && (isCheckpoint(last.status) || last.status === "interrupted");
  // With a question already queued, a second one is not taken: the reason says so and the text stays in the box.
  const blockedReason = offlineReason
    ? offlineReason
    : working
      ? workingBlockReason(queued !== null)
      : waiting
        ? "Answer the question above to continue."
        : paused
          ? "Continue or resume the paused question above, or press Stop."
          : null;
  const hasFiles = notebook.sources.length > 0;
  // Usable: at least one included file has been read. Checking: some file is still being read. Otherwise nothing is in use.
  const ready = notebook.sources.some((s) => s.included && (s.status === "ready" || s.status === "needs_attention"));
  const checking = notebook.sources.some((s) => s.status === "profiling");

  // The composer keeps the draft until the send succeeds; a failure stays visible in the composer (thrown) and the
  // retry path from a question card reports through the notice slot.
  async function send(goal: string, modelId?: string, quick: boolean = quickAnswer) {
    askNotifyPermission();
    const aside = sideTask(goal) !== null;
    setSending(true);
    try {
      if (aside) {
        if (!last) throw new Error("Start a task before adding a side request.");
        const signature = last.id + ":" + goal;
        if (sideRequest.current?.signature !== signature) sideRequest.current = { signature, key: crypto.randomUUID() };
        await api.createSide(last.id, goal, sideRequest.current.key, model?.id);
        sideRequest.current = null;
        setSideNonce((n) => n + 1);
      } else {
        if (quick) await api.createNotebookQuickAnswer(notebookId, goal, modelId ?? model?.id);
        else await api.createTurn(notebookId, goal, modelId ?? model?.id, approveActions, planFirst);
      }
    } catch (err) {
      throw new Error(errorMessage(err, "Couldn't send that. Try again."));
    } finally {
      setSending(false);
    }
    setDraft(undefined);
    if (!aside) setRewound(null);
    clearDraft(notebookId);
    changed();
  }

  // Rewind: the later questions are hidden (not deleted) and this one goes back in the box. Undo restores them.
  async function rewindTo(turnId: string) {
    try {
      const out = await api.rewindTurn(notebookId, turnId);
      setRewound(out);
      setDraft(out.prefill);
      changed();
    } catch (err) {
      onError(errorMessage(err, "Couldn't rewind. Try again."));
    }
  }

  async function undoRewind() {
    if (!rewound) return;
    try {
      await api.undoRewind(rewound.rewind_id);
      setRewound(null);
      setDraft("");
      changed();
    } catch (err) {
      setRewound(null);
      onError(errorMessage(err, "Couldn't undo that rewind."));
    }
  }

  // Fork: a new notebook that starts before this question. This one is left as it is.
  async function forkFrom(turnId: string) {
    try {
      const out = await api.forkTurn(notebookId, turnId);
      offerDraft(out.notebook_id, out.prefill);
      onOpenNotebook(out.notebook_id, out.prefill);
    } catch (err) {
      onError(errorMessage(err, "Couldn't fork. Try again."));
    }
  }

  async function stop() {
    if (!last) return;
    setStopping(true);
    try {
      const out = await api.cancel(last.id);
      const reply = stopReply(out.status, last.status);
      if (reply.asked) setStopAsked(last.id);
      else onNotice?.(reply.note);
    } catch (err) {
      onError(errorMessage(err, "Couldn't stop Prophet. Try again."));
    } finally {
      setStopping(false);
      changed();
    }
  }

  function onDrop(e: DragEvent<HTMLElement>) {
    e.preventDefault();
    setDragging(false);
    void uploads.addFiles(Array.from(e.dataTransfer.files));
  }

  // The file pickers behind the "+" menu and the drop zone. Files go into this notebook as sources.
  const pickers = (
    <>
      <input
        ref={input}
        type="file"
        multiple
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          void uploads.addFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      <input
        ref={folderInput}
        type="file"
        multiple
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        {...({ webkitdirectory: "" } as Record<string, string>)}
        onChange={(e) => {
          void uploads.addFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </>
  );
  // Files the "@" list can mention: the ones in use. They are shown as chips above, so they get no chip in the box.
  const mentions = notebook.sources
    .filter((s) => s.included && (s.status === "ready" || s.status === "needs_attention"))
    .map((s) => ({ key: s.id, name: s.name }));

  return (
    <div
      className="relative flex h-full min-h-0 flex-col"
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false);
      }}
      onDrop={onDrop}
    >
      {pickers}
      {pollError && (
        <p role="status" className="px-4 py-2 text-caption text-bad sm:px-6">
          {pollError}
        </p>
      )}
      <div id={THREAD_SCROLL_ID} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid w-full max-w-3xl grid-cols-1 gap-6 px-4 pt-6 pb-8 sm:px-6">
          <header className="grid gap-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <h1 className="min-w-0 flex-1 text-2xl leading-tight font-bold [overflow-wrap:anywhere] sm:text-3xl">{notebook.title}</h1>
              <div className="flex flex-wrap gap-2">
                <IconLink label="Export as Markdown" href={notebookMarkdownUrl(notebookId)} download icon={<FileText aria-hidden="true" className="size-5" />} />
                <IconLink label="Download all files" href={notebookDataUrl(notebookId)} download icon={<Download aria-hidden="true" className="size-5" />} />
              </div>
            </div>

            {hasFiles && (
              <div className="flex flex-wrap items-center gap-2" aria-label="Files">
                {notebook.sources.map((s) => {
                  const st = chipState(s);
                  return (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => setManage(true)}
                      title={`${s.name} · ${st.text}${s.included ? "" : " · not in use"}`}
                      className={cn(
                        "inline-flex min-h-10 max-w-full items-center gap-2 rounded-full border border-sand-2/30 bg-night-1 px-3.5 text-caption text-sand-0 transition-colors hover:border-sand-1 hover:bg-night-2",
                        !s.included && "opacity-80",
                      )}
                    >
                      <FileSpreadsheet aria-hidden="true" className="size-4 shrink-0 text-sand-1" />
                      <span className="truncate">{s.name}</span>
                      <span className={cn("inline-flex shrink-0 items-center gap-1", st.tone)}>
                        {st.icon}
                        <span className="text-sand-1">{st.text}</span>
                      </span>
                    </button>
                  );
                })}
                <IconButton
                  label={manage ? "Close" : "Manage"}
                  title={manage ? "Close" : "Manage"}
                  aria-expanded={manage}
                  icon={<SlidersHorizontal aria-hidden="true" className="size-5" />}
                  onClick={() => setManage((v) => !v)}
                  className={cn(manage && "bg-night-2 text-sand-0")}
                />
              </div>
            )}

            {notebook.sources.some((s) => isImagePath(s.name)) && (
              <div className="grid gap-4">
                {notebook.sources.filter((s) => isImagePath(s.name)).map((s) => (
                  <ImagePreview key={s.id} src={datasetFileUrl(s.dataset_id)} name={s.name} />
                ))}
              </div>
            )}
          </header>

          {uploads.uploading && (
            <p role="status" className="flex items-center gap-2 text-caption text-sand-1">
              <Spinner />
              Adding {uploads.uploading.name} ({uploads.uploading.done + 1} of {uploads.uploading.total})
            </p>
          )}

          {uploads.notes.length > 0 && (
            <ul className="grid gap-2" aria-label="File messages">
              {uploads.notes.map((n) => (
                <li key={n.id} role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-bad/40 p-3 text-caption">
                  <span className="min-w-0 [overflow-wrap:anywhere]">
                    <span className="font-semibold text-sand-0">{n.name}: </span>
                    <span className="text-bad">{n.message}</span>
                  </span>
                  <button
                    type="button"
                    aria-label={`Dismiss message about ${n.name}`}
                    onClick={() => uploads.dismiss(n.id)}
                    className="grid size-9 shrink-0 place-items-center rounded-lg text-sand-1 hover:bg-night-2 hover:text-sand-0"
                  >
                    <X aria-hidden="true" className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
          )}

          <InstructionsPanel key={notebookId} notebookId={notebookId} initial={notebook.instructions} />
          <SharingPanel notebookId={notebookId} />

          {manage && hasFiles && (
            <SourcesPanel notebookId={notebookId} sources={notebook.sources} tables={notebook.tables} uploads={uploads} onChanged={changed} />
          )}

          {!hasFiles && notebook.turns.length === 0 && (
            <button
              type="button"
              onClick={() => input.current?.click()}
              className="grid justify-items-center gap-2 rounded-3xl border border-dashed border-sand-2/40 px-6 py-14 text-center transition-colors hover:border-sand-1 hover:bg-night-1"
            >
              <Upload aria-hidden="true" className="size-8 text-sand-1" />
              <span className="text-xl font-bold text-sand-0">Drop your spreadsheets here</span>
              <span className="text-base text-sand-1">or choose files. Excel, CSV, ODS, Parquet and more. Add as many as you like.</span>
            </button>
          )}

          {hasFiles && notebook.turns.length === 0 && (
            <div className="grid gap-3 pt-2">
              <p className="text-lg text-sand-1">
                {ready
                  ? "Ask anything about your files. Prophet shows the steps it took and the code it ran."
                  : checking
                    ? "Prophet is checking your files."
                    : "None of your files are in use. Include a file under Manage to ask questions."}
              </p>
              {ready && (
                <ul className="flex flex-wrap gap-2">
                  {STARTERS.map((s) => (
                    <li key={s}>
                      <button
                        type="button"
                        onClick={() => setDraft(s)}
                        className="min-h-10 rounded-full border border-sand-2/35 px-4 text-base text-sand-0 transition-colors hover:border-sand-1 hover:bg-night-2"
                      >
                        {s}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {notebook.turns.length > 0 && (
            <ol aria-label="Questions" className="grid gap-10">
              {notebook.turns.map((t, i) => (
                <li key={t.id}>
                  <NotebookTurn
                    missionId={t.id}
                    tools={tools}
                    onFollowUp={setDraft}
                    models={models}
                    onRerun={(modelId, quick) =>
                      void send(t.goal, modelId ?? undefined, quick).catch((err) => onError(errorMessage(err, "Couldn't send that. Try again.")))
                    }
                    showFollowUps={i === notebook.turns.length - 1}
                    onRetry={(goal) => void send(goal).catch((err) => onError(errorMessage(err, "Couldn't send that. Try again.")))}
                    onEdit={setDraft}
                    onNotebookChange={refresh}
                    checkpoint={{
                      onFork: () => forkFrom(t.id),
                      onRewind: () => rewindTo(t.id),
                      rewindBlocked: working || waiting || paused ? "Rewind is off while Prophet is working. Press Stop first." : null,
                    }}
                  />
                  <SideRequests rootId={t.id} refreshKey={sideNonce} tools={tools} onEdit={setDraft} />
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>

      <div className="px-4 pt-1 pb-3 sm:px-6">
        <div className="mx-auto w-full max-w-3xl">
          {rewound && (
            <p role="status" className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-sand-2/25 bg-night-1 px-4 py-2 text-caption text-sand-1">
              <span>
                Rewound to before that question.{" "}
                {rewound.dropped.length === 1 ? "1 question is" : `${rewound.dropped.length} questions are`} hidden
                {rewound.tables_hidden.length > 0 && `, with ${rewound.tables_hidden.length === 1 ? "1 table version" : `${rewound.tables_hidden.length} table versions`}`}. Sending a
                question makes it final.
              </span>
              <button type="button" onClick={() => void undoRewind()} className="rounded-md px-2 py-1 font-semibold text-sand-0 underline underline-offset-2 hover:bg-night-2">
                Undo
              </button>
            </p>
          )}
          {queued !== null && (
            <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-sand-2/30 bg-night-2 px-3 py-2 text-caption">
              <ListPlus aria-hidden="true" className="size-4 shrink-0 text-sand-2" />
              <span className="min-w-0 flex-1 truncate text-sand-0">
                <span className="text-sand-2">{working ? "Queued next: " : "Not sent yet: "}</span>
                {plainGoal(queued)}
              </span>
              {working && last && last.mode !== "quick" && (
                <button
                  type="button"
                  onClick={() => {
                    const text = plainGoal(queued);
                    setQueued(null);
                    void api
                      .addRunNote(last.id, text)
                      .catch((err) => {
                        setQueued(queued);
                        onError(errorMessage(err, "Couldn't send the note. Try again."));
                      });
                  }}
                  title="Prophet reads it at its next step and changes course if it needs to"
                  className="rounded-md px-2 py-1 font-semibold text-sand-0 underline underline-offset-2 hover:bg-night-1"
                >
                  Tell Prophet now
                </button>
              )}
              {!working && (
                <button
                  type="button"
                  onClick={() => {
                    const text = queued;
                    setQueued(null);
                    void send(text).catch((err) => {
                      setQueued(text);
                      onError(errorMessage(err, "Couldn't send that. Try again."));
                    });
                  }}
                  className="rounded-md px-2 py-1 font-semibold text-sand-0 underline underline-offset-2 hover:bg-night-1"
                >
                  Send now
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setDraft(queued);
                  setQueued(null);
                }}
                className="rounded-md px-2 py-1 text-sand-1 underline underline-offset-2 hover:bg-night-1"
              >
                Edit
              </button>
              <button type="button" onClick={() => setQueued(null)} className="rounded-md px-2 py-1 text-sand-1 underline underline-offset-2 hover:bg-night-1">
                Remove
              </button>
            </div>
          )}
          <Composer
            draftKey={composerDraftKey({ notebookId, missionId: null })}
            stopNote={stopNote((stopAsked !== null && stopAsked === last?.id) || last?.cancel_requested === true, last?.status ?? "")}
            suggestQuick={quickAnswer ? undefined : () => setQuickAnswer(true)}
            onSend={send}
            onQueue={queued === null ? setQueued : undefined}
            busy={sending}
            blockedReason={blockedReason}
            initial={draft}
            working={working || waiting || paused}
            onStop={() => void stop()}
            stopping={stopping}
            quick={{
              attachments: [],
              mentions,
              tools: Object.values(tools),
              skills: SKILLS,
              allowSide: last !== null,
              onAddFiles: (files) => void uploads.addFiles(files),
              onOpenFiles: () => input.current?.click(),
              onOpenFolder: () => folderInput.current?.click(),
            }}
            footer={
              <>
              <QuickAnswerToggle on={quickAnswer} onChange={setQuickAnswer} filesNote />
              <PlanFirstToggle on={planFirst} onChange={setPlanFirst} disabled={quickAnswer} />
              <ApproveActionsToggle on={approveActions} onChange={setApproveActions} disabled={quickAnswer} />
              <ComposerControls
                models={models}
                catalogStatus={catalogStatus}
                selected={model}
                onSelect={onSelectModel}
                onOpenSettings={onOpenSettings}
              />
              </>
            }
            placeholder={
              quickAnswer
                ? "Ask for a current figure or fact (your files are not read)"
                : notebook.turns.length === 0
                  ? "Ask a question about your files"
                  : "Ask a follow-up question"
            }
          />
        </div>
      </div>

      {dragging && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-3 z-10 grid place-items-center rounded-3xl border-2 border-dashed border-ember bg-night-0/85 text-xl font-bold text-sand-0"
        >
          Drop to add to this notebook
        </div>
      )}
    </div>
  );
}
