import { BarChart3, BookOpen, EyeOff, Menu, PanelLeft, PanelLeftClose, PanelRight, Plus, ScanSearch, Settings as SettingsIcon, Undo2, Upload, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import logo from "./public/logo.png";
import { Composer, type Attachment } from "./components/Composer";
import { ComposerControls } from "./components/ComposerControls";
import { NotebookView } from "./components/NotebookView";
import { SettingsModal } from "./components/SettingsModal";
import { Sidebar, type ItemKind } from "./components/Sidebar";
import { Turn } from "./components/Turn";
import { ThemeToggle } from "./components/ThemeToggle";
import { Button, Card, IconButton, Spinner } from "./components/ui";
import { api, type ArtifactRun, type DatasetRef, type Mission, type MissionRow, type NotebookRow, type ToolInfo } from "./lib/api";
import { offerDraft } from "./lib/checkpoint";
import { useConnection } from "./lib/useConnection";
import { errorMessage } from "./lib/format";
import { parseRoute, pathFor, routeFor } from "./lib/route";
import { SKILLS } from "./lib/skills";
import { useMission } from "./lib/useMission";
import { recordedModelOf, useModelCatalog, useSelectedModel } from "./lib/useModels";
import { cn, isWorking } from "./lib/utils";
import { ActivityPanel } from "./components/ActivityPanel";
import { ResizeHandle } from "./components/ResizeHandle";
import { useResizable } from "./lib/useResizable";
import { CommandPalette } from "./components/CommandPalette";
import { ShortcutSheet } from "./components/ShortcutSheet";
import { QuickAnswerToggle } from "./components/QuickAnswerToggle";
import { TemporaryToggle } from "./components/TemporaryToggle";
import { ToolsToggle } from "./components/ToolsToggle";
import { PlanFirstToggle } from "./components/PlanFirstToggle";
import { ApproveActionsToggle } from "./components/ApproveActionsToggle";
import { OFF_TOOLS_KEY, parseOffTools } from "./lib/offTools";
import { plainGoal } from "./lib/mentions";
import { askNotifyPermission } from "./lib/notify";
import { useFinishNotices } from "./lib/useFinishNotices";
import { onInsert } from "./lib/insert";
import { attachmentSendBlock } from "./lib/attachments";
import { isQuickRun } from "./lib/quickRun";
import { pollBanner } from "./lib/pollBanner";
import { followTop } from "./lib/followTop";
import { localStore, readFrom, sessionStore, writeTo } from "./lib/storage";
import { draftKey as composerDraftKey } from "./lib/composerDraft";
import { stopNote, stopReply } from "./lib/stopNote";
import { latestGate } from "./lib/latestRequest";
import { appendPage } from "./lib/paging";
import { sendBlockReason } from "./lib/connection";

// Notebooks and quick forecasts load in pages of this size; "Show more" loads the next one.
const NOTEBOOK_PAGE = 50;
const MISSION_PAGE = 200;

// One notice slot above the main column. Errors are never swallowed: they land here until dismissed.
type Notice = { id: number; message: string; tone: "error" | "info"; action?: { label: string; run: () => void }; ttlMs?: number };

export default function App() {
  const [missions, setMissions] = useState<MissionRow[]>([]);
  const [notebooks, setNotebooks] = useState<NotebookRow[]>([]);
  // Where the next page of notebooks starts; null when the list is complete (or the API does not page).
  const [notebooksNext, setNotebooksNext] = useState<number | null>(null);
  const [loadingNotebooks, setLoadingNotebooks] = useState(false);
  // The same for quick forecasts: where the next page starts, null when the list is complete (or the API does not page).
  const [missionsNext, setMissionsNext] = useState<number | null>(null);
  const [loadingMissions, setLoadingMissions] = useState(false);
  const missionCount = useRef(MISSION_PAGE);
  // How many notebooks are shown, so a refresh keeps the pages already loaded.
  const notebookCount = useRef(NOTEBOOK_PAGE);
  // The address carries the place: /n/<id> opens a notebook, /c/<id> a quick forecast.
  const [selectedNotebookId, setSelectedNotebookId] = useState<string | null>(() => {
    const r = parseRoute(window.location.pathname);
    return r?.kind === "n" ? r.id : null;
  });
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    const r = parseRoute(window.location.pathname);
    return r?.kind === "c" ? r.id : null;
  });
  const [health, setHealth] = useState<{ ok: boolean; nim_keys_configured: boolean } | null>(null);
  const [tools, setTools] = useState<Record<string, ToolInfo>>({});
  const [navOpen, setNavOpen] = useState(false);
  // Desktop sidebar can be collapsed out of the way; the choice is remembered per browser (best effort).
  const [sidebarHidden, setSidebarHidden] = useState<boolean>(() => {
    try {
      return readFrom(localStore, "prophet.sidebarHidden") === "1";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      writeTo(localStore, "prophet.sidebarHidden", sidebarHidden ? "1" : "0");
    } catch {
      /* storage unavailable: the sidebar simply starts open next time */
    }
  }, [sidebarHidden]);
  // Both side panels are resized by dragging their inner edge (owner, 2026-11-27). The right panel shows what the current
  // round is doing: background tasks, sub-agents, output files, and the tools and skills it used.
  const left = useResizable("prophet.leftWidth", { initial: 288, min: 220, max: 480, side: "left" });
  const right = useResizable("prophet.rightWidth", { initial: 340, min: 260, max: 640, side: "right" });
  const [activityHidden, setActivityHidden] = useState<boolean>(() => {
    try {
      return readFrom(localStore, "prophet.activityHidden") === "1";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      writeTo(localStore, "prophet.activityHidden", activityHidden ? "1" : "0");
    } catch {
      /* storage unavailable: the panel simply starts open next time */
    }
  }, [activityHidden]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const connection = useConnection();
  const [runs, setRuns] = useState<ArtifactRun[]>([]);
  const [draft, setDraft] = useState<string | undefined>(undefined);
  const [sending, setSending] = useState(false);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const attachSeq = useRef(0);
  const [stopping, setStopping] = useState(false);
  // The mission the API accepted a stop for while it was still running ("cancelling"). Kept until the run ends.
  const [stopAsked, setStopAsked] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  // A notice with ttlMs clears itself. Only the notice it was set for is cleared, so a newer one is never removed early.
  const noticeId = notice?.id;
  const noticeTtl = notice?.ttlMs;
  useEffect(() => {
    if (noticeId === undefined || !noticeTtl) return;
    const timer = window.setTimeout(() => setNotice((n) => (n?.id === noticeId ? null : n)), noticeTtl);
    return () => window.clearTimeout(timer);
  }, [noticeId, noticeTtl]);
  const { mission, error: pollError, gone: pollGone, refresh } = useMission(selectedId);
  useFinishNotices(selectedId, selectedNotebookId);
  // The composer's model belongs to the session on screen. A choice made there is kept for that session; otherwise the
  // session uses the model it was started with. A blank new session starts on the last model used.
  const catalog = useModelCatalog();
  const [notebookModel, setNotebookModel] = useState<{ notebookId: string; modelId: string | null | undefined; fresh?: boolean } | null>(null);
  const sessionKey = selectedNotebookId ? `n:${selectedNotebookId}` : selectedId ? `c:${selectedId}` : null;
  // undefined: nothing to read yet (a blank session, or one still loading). null: the session used the default chain.
  const recordedId = selectedNotebookId
    ? notebookModel?.notebookId === selectedNotebookId
      ? notebookModel.modelId
      : undefined
    : mission && mission.id === selectedId
      ? recordedModelOf(mission.budget)
      : undefined;
  const { model, choose: chooseModel } = useSelectedModel(catalog.selectable, {
    key: sessionKey,
    recordedId,
    fresh: selectedNotebookId ? notebookModel?.notebookId === selectedNotebookId && notebookModel.fresh === true : false,
  });
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const menuButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const wasNavOpen = useRef(false);

  const showError = (message: string) => setNotice({ id: Date.now(), message, tone: "error" });

  // Keys can change in Settings, so the header's "model key" state is read again when the page closes.
  const closeSettings = () => {
    setSettingsOpen(false);
    api.health().then(setHealth).catch(() => undefined);
    catalog.reload();
  };

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
    api
      .tools()
      .then((list) => setTools(Object.fromEntries(list.map((t) => [t.name, t]))))
      .catch(() => showError("Couldn't load the tool list. Refresh the page to try again."));
  }, []);

  const refreshList = useCallback(() => {
    const failed = () =>
      setNotice({ id: Date.now(), message: "Couldn't refresh your list. Check the connection and try again.", tone: "error" });
    api
      .missionsPage({ limit: Math.max(MISSION_PAGE, missionCount.current), offset: 0 })
      .then((p) => {
        missionCount.current = p.items.length;
        setMissions(p.items);
        setMissionsNext(p.nextOffset);
      })
      .catch(failed);
    api
      .notebooksPage({ limit: Math.max(NOTEBOOK_PAGE, notebookCount.current), offset: 0 })
      .then((p) => {
        notebookCount.current = p.items.length;
        setNotebooks(p.items);
        setNotebooksNext(p.nextOffset);
      })
      .catch(failed);
  }, []);

  const showMoreMissions = () => {
    if (missionsNext === null || loadingMissions) return;
    setLoadingMissions(true);
    api
      .missionsPage({ limit: MISSION_PAGE, offset: missionsNext })
      .then((p) => {
        missionCount.current += p.items.length;
        setMissions((prev) => appendPage(prev, p.items, (m) => m.id));
        setMissionsNext(p.nextOffset);
      })
      .catch(() => showError("Couldn't load more forecasts. Try again."))
      .finally(() => setLoadingMissions(false));
  };

  const showMoreNotebooks = () => {
    if (notebooksNext === null || loadingNotebooks) return;
    setLoadingNotebooks(true);
    api
      .notebooksPage({ limit: NOTEBOOK_PAGE, offset: notebooksNext })
      .then((p) => {
        notebookCount.current += p.items.length;
        setNotebooks((prev) => appendPage(prev, p.items, (n) => n.id));
        setNotebooksNext(p.nextOffset);
      })
      .catch(() => showError("Couldn't load more notebooks. Try again."))
      .finally(() => setLoadingNotebooks(false));
  };

  useEffect(() => {
    refreshList();
  }, [refreshList, selectedId, selectedNotebookId, mission?.status]);

  // A sidebar row that says it is working is reloaded until it stops saying so: nothing else tells the list that a run
  // in another notebook finished or was stopped.
  const listWorking = [...notebooks, ...missions].some((r) => r.status && isWorking(r.status));
  useEffect(() => {
    if (!listWorking) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) refreshList();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [listWorking, refreshList]);

  // Keep the address in step with what is open, so the link can be copied, bookmarked or reloaded.
  useEffect(() => {
    const want = pathFor(routeFor(selectedNotebookId, selectedId));
    if (window.location.pathname !== want) window.history.pushState(null, "", want);
  }, [selectedNotebookId, selectedId]);

  // Back and forward move between what was open.
  useEffect(() => {
    const onPop = () => {
      const r = parseRoute(window.location.pathname);
      setSelectedNotebookId(r?.kind === "n" ? r.id : null);
      setSelectedId(r?.kind === "c" ? r.id : null);
      setNavOpen(false);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  // A link to something that is gone (deleted, or from another machine) lands on the start page with a notice, and a
  // forecast that belongs to a notebook opens in its notebook.
  useEffect(() => {
    const r = parseRoute(window.location.pathname);
    if (!r) return;
    const home = (message: string) => {
      window.history.replaceState(null, "", "/");
      setSelectedNotebookId(null);
      setSelectedId(null);
      setNotice({ id: Date.now(), message, tone: "info", ttlMs: 6000 });
    };
    if (r.kind === "n") {
      api.notebook(r.id).catch(() => home("That notebook isn't here. It may have been deleted."));
    } else {
      api
        .mission(r.id)
        .then((m) => {
          if (!m.notebook_id) return;
          window.history.replaceState(null, "", pathFor({ kind: "n", id: m.notebook_id }));
          setSelectedId(null);
          setSelectedNotebookId(m.notebook_id);
        })
        .catch(() => home("That chat isn't here. It may have been deleted."));
    }
  }, []);

  const eventCount = mission?.events.length ?? 0;
  // The files of one forecast never show under another: they are cleared when the item changes, and a reply that arrives
  // after the item changed (or after a newer request) is dropped.
  useEffect(() => {
    setRuns([]);
  }, [selectedId]);
  useEffect(() => {
    if (!selectedId) {
      setRuns([]);
      return;
    }
    const gate = latestGate();
    const token = gate.begin();
    api
      .artifacts(selectedId)
      .then((r) => {
        if (gate.isCurrent(token)) setRuns(r);
      })
      .catch(() => {
        if (gate.isCurrent(token)) setRuns([]);
      });
    return () => gate.cancel();
  }, [selectedId, mission?.status, eventCount]);

  // Follow the work down the page, unless the person has scrolled up to read. (Notebooks follow their own thread.)
  // Another item starts afresh: the start page at its top, a run at its newest line.
  useEffect(() => {
    stick.current = true;
  }, [selectedId]);
  useEffect(() => {
    const el = scroller.current;
    const top = el && followTop({ onStartPage: selectedId === null, stick: stick.current, scrollHeight: el.scrollHeight });
    if (el && top !== null) el.scrollTo({ top });
  }, [eventCount, mission?.status, runs.length, selectedId]);

  useEffect(() => {
    if (!navOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setNavOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);

  // Focus moves into the drawer when it opens and returns to the menu button when it closes.
  useEffect(() => {
    if (navOpen) closeButton.current?.focus();
    else if (wasNavOpen.current) menuButton.current?.focus();
    wasNavOpen.current = navOpen;
  }, [navOpen]);

  // Staged files belong to the view they were added in: switching to another item clears them, so nothing carries over.
  const openNotebook = (id: string) => {
    if (id !== selectedNotebookId) setAttachments([]);
    setSelectedNotebookId(id);
    setSelectedId(null);
    setNavOpen(false);
  };

  const openMission = (id: string) => {
    stick.current = true;
    if (id !== selectedId) setAttachments([]);
    setSelectedNotebookId(null);
    setSelectedId(id);
    setNavOpen(false);
  };

  const newNotebook = async () => {
    try {
      const nb = await api.createNotebook("New notebook");
      openNotebook(nb.id);
      refreshList();
    } catch (err) {
      setDraft(undefined);
      showError(errorMessage(err, "Couldn't create a notebook. Try again."));
    }
  };

  // Hiding is reversible: the notice offers Undo, which restores the forecast to the list.
  const hideMission = async (id: string) => {
    try {
      await api.archiveMission(id);
      refreshList();
      setNotice({
        id: Date.now(),
        message: "Forecast hidden.",
        tone: "info",
        action: {
          label: "Undo",
          run: () => {
            api
              .unarchiveMission(id)
              .then(() => {
                refreshList();
                setNotice(null);
              })
              .catch((err) => showError(errorMessage(err, "Couldn't restore this forecast. Try again.")));
          },
        },
      });
    } catch (err) {
      showError(errorMessage(err, "Couldn't hide this forecast. Try again."));
    }
  };

  // Files are added to the quick forecast as data sets. Each one uploads in the background; the question waits for them.
  const addAttachments = (files: File[]) => {
    const usable = files.filter((f) => f.name && !f.name.startsWith("."));
    if (usable.length === 0) return;
    const items = usable.map((file) => ({ key: `att-${++attachSeq.current}`, file }));
    setAttachments((prev) => [...prev, ...items.map(({ key, file }) => ({ key, name: file.name, status: "uploading" as const, file }))]);
    let next = 0;
    const worker = async () => {
      while (next < items.length) {
        const { key, file } = items[next++];
        await uploadAttachment(key, file);
      }
    };
    // Three at a time: quick enough for folders with many files, and gentle on the local server.
    void Promise.all([worker(), worker(), worker()]);
  };

  const uploadAttachment = async (key: string, file: File) => {
    try {
      const meta = await api.uploadDataset(file);
      setAttachments((prev) => prev.map((a) => (a.key === key ? { ...a, status: "ready" as const, datasetId: meta.id } : a)));
    } catch (err) {
      const message = errorMessage(err, "Couldn't add this file.");
      setAttachments((prev) => prev.map((a) => (a.key === key ? { ...a, status: "failed" as const, message } : a)));
    }
  };

  // Tries a failed file again with the same file the person attached. The send stays blocked until it is ready or removed.
  const retryAttachment = (key: string) => {
    const file = attachments.find((a) => a.key === key)?.file;
    if (!file) return;
    setAttachments((prev) => prev.map((a) => (a.key === key ? { ...a, status: "uploading" as const, message: undefined } : a)));
    void uploadAttachment(key, file);
  };

  const removeAttachment = (key: string) => setAttachments((prev) => prev.filter((a) => a.key !== key));
  const readyDatasetIds = () => attachments.flatMap((a) => (a.status === "ready" && a.datasetId ? [a.datasetId] : []));

  const renameItem = async (kind: ItemKind, id: string, title: string) => {
    try {
      if (kind === "forecast") await api.renameMission(id, title);
      else await api.patchNotebook(id, { title });
      refreshList();
    } catch (err) {
      showError(errorMessage(err, "Couldn't rename this. Try again."));
    }
  };

  const pinItem = async (kind: ItemKind, id: string, pinned: boolean) => {
    try {
      if (kind === "forecast") await api.pinMission(id, pinned);
      else await api.patchNotebook(id, { pinned });
      refreshList();
    } catch (err) {
      showError(errorMessage(err, "Couldn't change the pin. Try again."));
    }
  };

  const archiveItem = (kind: ItemKind, id: string) => {
    if (kind === "forecast") {
      void hideMission(id);
      return;
    }
    api
      .patchNotebook(id, { archived: true })
      .then(() => {
        if (selectedNotebookId === id) setSelectedNotebookId(null);
        refreshList();
        setNotice({ id: Date.now(), message: "Notebook archived.", tone: "info" });
      })
      .catch((err) => showError(errorMessage(err, "Couldn't archive this notebook. Try again.")));
  };

  const deleteItem = async (kind: ItemKind, id: string) => {
    try {
      if (kind === "forecast") {
        await api.deleteMission(id);
        if (selectedId === id) setSelectedId(null);
      } else {
        await api.deleteNotebook(id);
        if (selectedNotebookId === id) setSelectedNotebookId(null);
      }
      setAttachments([]);
      refreshList();
      setNotice({ id: Date.now(), message: kind === "forecast" ? "Forecast deleted." : "Notebook deleted.", tone: "info", ttlMs: 2000 });
    } catch (err) {
      showError(errorMessage(err, "Couldn't delete this. Try again."));
    }
  };

  // Temporary chat: the next quick forecast is not kept in the history or search. Lasts for this browser session.
  const [temporary, setTemporaryState] = useState(() => readFrom(sessionStore, "prophet.temporary") === "1");
  const setTemporary = (on: boolean) => {
    setTemporaryState(on);
    writeTo(sessionStore, "prophet.temporary", on ? "1" : "0");
  };

  // Tools turned off for the next forecast. Kept for this browser session, like the temporary switch.
  const [offTools, setOffToolsState] = useState<string[]>(() => parseOffTools(readFrom(sessionStore, OFF_TOOLS_KEY)));
  const setOffTools = (list: string[]) => {
    setOffToolsState(list);
    writeTo(sessionStore, OFF_TOOLS_KEY, JSON.stringify(list));
  };
  // Plan first: the person approves a plan before the first tool runs. Kept for this browser session.
  const [planFirst, setPlanFirstState] = useState(() => readFrom(sessionStore, "prophet.planFirst") === "1");
  const setPlanFirst = (on: boolean) => {
    setPlanFirstState(on);
    writeTo(sessionStore, "prophet.planFirst", on ? "1" : "0");
  };
  // Approve actions: a step that saves or sends something waits for the person. Kept for this browser session.
  const [approveActions, setApproveActionsState] = useState(() => readFrom(sessionStore, "prophet.approveActions") === "1");
  const setApproveActions = (on: boolean) => {
    setApproveActionsState(on);
    writeTo(sessionStore, "prophet.approveActions", on ? "1" : "0");
  };

  const start = async (goal: string, datasetIds: string[] = [], modelId?: string) => {
    askNotifyPermission();
    setSending(true);
    try {
      const { id } = await api.createMission(goal, datasetIds, modelId ?? model?.id, temporary, offTools, planFirst, approveActions);
      stick.current = true;
      setSelectedNotebookId(null);
      setSelectedId(id);
      setDraft(undefined);
      setNavOpen(false);
      if (datasetIds.length > 0) setAttachments([]);
      refreshList();
    } catch (err) {
      throw new Error(errorMessage(err, "Couldn't start the forecast. Try again."));
    } finally {
      setSending(false);
    }
  };

  // A saved prompt chosen in the palette lands in the quick-forecast box when no notebook is open (the notebook takes it then).
  useEffect(() => (selectedNotebookId === null ? onInsert((text) => setDraft(text)) : undefined), [selectedNotebookId]);

  // Quick answer: one web search and one cited reply, for a current figure or fact. Remembered across visits.
  const [quickAnswer, setQuickAnswerState] = useState(() => readFrom(localStore, "prophet.quickAnswer") === "1");
  const setQuickAnswer = (on: boolean) => {
    setQuickAnswerState(on);
    writeTo(localStore, "prophet.quickAnswer", on ? "1" : "0");
  };
  const startQuick = async (goal: string, modelId?: string) => {
    askNotifyPermission();
    setSending(true);
    try {
      const { id } = await api.createQuickAnswer(goal, modelId ?? model?.id, temporary);
      stick.current = true;
      setSelectedNotebookId(null);
      setSelectedId(id);
      setDraft(undefined);
      setNavOpen(false);
      refreshList();
    } catch (err) {
      throw new Error(errorMessage(err, "Couldn't start the quick answer. Try again."));
    } finally {
      setSending(false);
    }
  };

  const newForecast = () => {
    setSelectedNotebookId(null);
    setSelectedId(null);
    setDraft(undefined);
    setNavOpen(false);
  };

  // Fork and Rewind on a quick forecast, which has one message and nothing before it. Both give the message and its files back
  // in a fresh box. A fork leaves the forecast as it is; a rewind hides it (as Hide does) and offers Undo.
  const filesBack = (ds: DatasetRef[]) =>
    setAttachments(ds.map((d) => ({ key: `att-${++attachSeq.current}`, name: d.name, status: "ready" as const, datasetId: d.id })));

  const forkForecast = (m: Mission) => {
    newForecast();
    setDraft(m.goal);
    filesBack(m.datasets ?? []);
    setNotice({ id: Date.now(), message: "Forked. The original forecast is unchanged.", tone: "info", ttlMs: 4000 });
  };

  const rewindForecast = async (m: Mission) => {
    try {
      const out = await api.rewindMission(m.id);
      newForecast();
      setDraft(out.prefill);
      filesBack(m.datasets ?? []);
      refreshList();
      setNotice({
        id: Date.now(),
        message: "Rewound. The forecast is hidden.",
        tone: "info",
        action: {
          label: "Undo",
          run: () => {
            api
              .undoRewind(out.rewind_id)
              .then(() => {
                refreshList();
                setNotice(null);
                openMission(m.id);
              })
              .catch((err) => showError(errorMessage(err, "Couldn't undo that rewind.")));
          },
        },
      });
    } catch (err) {
      showError(errorMessage(err, "Couldn't rewind. Try again."));
    }
  };

  // Fork from a notebook: the new notebook opens with the forked message in its box.
  const openForked = (id: string, prefill: string) => {
    offerDraft(id, prefill);
    openNotebook(id);
    refreshList();
    setNotice({ id: Date.now(), message: "Forked. The original notebook is unchanged.", tone: "info", ttlMs: 4000 });
  };

  const stopForecast = async () => {
    if (!selectedId) return;
    setStopping(true);
    try {
      const out = await api.cancel(selectedId);
      // Whatever the server answers, the person is told: a stop in progress, or that the run had already ended.
      const reply = stopReply(out.status, mission?.status);
      if (reply.asked) setStopAsked(selectedId);
      else setNotice({ id: Date.now(), message: reply.note, tone: "info", ttlMs: 5000 });
    } catch (err) {
      showError(errorMessage(err, "Couldn't stop Prophet. Try again."));
    } finally {
      setStopping(false);
      refresh();
      refreshList();
    }
  };

  const noKeys = health !== null && !health.nim_keys_configured;
  const pollState = pollBanner({ error: pollError, gone: pollGone });
  const apiDown = health === null && pollState === "retrying";
  const current = mission && mission.id === selectedId ? mission : null;
  const inNotebook = selectedNotebookId !== null;
  const waitingOnYou = current?.status === "waiting_user";
  // A file still uploading, or one that failed, is not sent with the question: the send waits, or the person removes or retries it.
  const attachmentBlock = attachmentSendBlock(attachments);
  // Offline, Send is blocked with the reason, and the unsent text stays in the box (kept per item for this session).
  const offlineReason = sendBlockReason(connection?.tone !== "offline");
  const blockedReason = offlineReason
    ? offlineReason
    : noKeys
    ? "Prophet needs a model key before it can start."
    : waitingOnYou
      ? "Answer the question above to continue."
      : current && isWorking(current.status)
        ? "Prophet is working. Press Stop to interrupt it."
        : attachmentBlock;

  const sidebar = (
    <Sidebar
      notebooks={notebooks}
      missions={missions}
      selectedNotebookId={selectedNotebookId}
      selectedMissionId={selectedId}
      onSelectNotebook={openNotebook}
      onSelectMission={openMission}
      onNewNotebook={() => void newNotebook()}
      onNewForecast={newForecast}
      onRename={(kind, id, title) => void renameItem(kind, id, title)}
      onPin={(kind, id, pinned) => void pinItem(kind, id, pinned)}
      onArchive={archiveItem}
      onDelete={(kind, id) => void deleteItem(kind, id)}
      hasMoreNotebooks={notebooksNext !== null}
      loadingMore={loadingNotebooks}
      onShowMoreNotebooks={showMoreNotebooks}
      hasMoreForecasts={missionsNext !== null}
      loadingForecasts={loadingMissions}
      onShowMoreForecasts={showMoreMissions}
    />
  );

  return (
    <div className="flex h-dvh bg-night-0 text-sand-0">
      {/* The connection line is fixed over the page, so it never moves the layout. The region stays in place so a change is announced. */}
      <div role="status" aria-live="polite" className="pointer-events-none fixed inset-x-0 top-3 z-50 flex justify-center px-4">
        {connection && (
          <p
            className={cn(
              "max-w-xl rounded-md border px-4 py-2 text-sm shadow-lg",
              connection.tone === "offline" ? "border-ember/60 bg-night-1 text-sand-0" : "border-sand-2/30 bg-night-1 text-sand-0",
            )}
          >
            {connection.text}
          </p>
        )}
      </div>
      <aside style={{ width: left.width }} className={cn("relative shrink-0 flex-col gap-5 border-r border-sand-2/20 bg-night-1/50 p-4", sidebarHidden ? "hidden" : "hidden lg:flex", left.dragging && "select-none")} inert={navOpen}>
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2.5 px-2">
            <img src={logo} alt="" aria-hidden="true" width={32} height={32} className="size-8 shrink-0 rounded-md object-cover" />
            <h1 className="font-display text-2xl font-semibold">Prophet</h1>
          </div>
          <div className="flex items-center">
            <ThemeToggle />
            <IconButton label="Settings" icon={<SettingsIcon aria-hidden="true" className="size-5" />} onClick={() => setSettingsOpen(true)} />
            <IconButton label="Hide" aria-expanded={true} icon={<PanelLeftClose aria-hidden="true" className="size-5" />} onClick={() => setSidebarHidden(true)} />
          </div>
        </div>
        <div className="min-h-0 flex-1">{sidebar}</div>
        <ResizeHandle label="Resize the sidebar" side="left" width={left.width} min={left.min} max={left.max} dragging={left.dragging} handle={left.handle} />
      </aside>

      {navOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button type="button" tabIndex={-1} aria-hidden="true" onClick={() => setNavOpen(false)} className="absolute inset-0 bg-black/60" />
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Workspace"
            className="absolute inset-y-0 left-0 flex w-[86%] max-w-80 flex-col gap-4 bg-night-1 p-4"
          >
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-2.5 px-2">
                <img src={logo} alt="" aria-hidden="true" width={32} height={32} className="size-8 shrink-0 rounded-md object-cover" />
                <span className="font-display text-2xl font-semibold">Prophet</span>
              </span>
              <div className="flex items-center">
                <ThemeToggle />
                <IconButton label="Settings" icon={<SettingsIcon aria-hidden="true" className="size-5" />} onClick={() => setSettingsOpen(true)} />
                <IconButton ref={closeButton} label="Close" icon={<X aria-hidden="true" className="size-5" />} onClick={() => setNavOpen(false)} />
              </div>
            </div>
            <div className="min-h-0 flex-1">{sidebar}</div>
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col" inert={navOpen}>
        {sidebarHidden && (
          <div className="hidden items-center border-b border-sand-2/20 px-3 py-2 lg:flex">
            <IconButton label="Show" icon={<PanelLeft aria-hidden="true" className="size-5" />} onClick={() => setSidebarHidden(false)} />
            <ThemeToggle />
          </div>
        )}
        <header className="flex items-center justify-between gap-2 border-b border-sand-2/20 px-3 py-2 lg:hidden">
          <IconButton ref={menuButton} label="Open" aria-expanded={navOpen} icon={<Menu aria-hidden="true" className="size-5" />} onClick={() => setNavOpen(true)} />
          <span className="flex items-center gap-2"><img src={logo} alt="" aria-hidden="true" width={28} height={28} className="size-7 rounded-md object-cover" /><span className="font-display text-xl font-semibold">Prophet</span></span>
          <div className="flex items-center">
            <ThemeToggle />
            <IconButton label="Notebook" icon={<Plus aria-hidden="true" className="size-5" />} onClick={() => void newNotebook()} />
            <IconButton label="Settings" icon={<SettingsIcon aria-hidden="true" className="size-5" />} onClick={() => setSettingsOpen(true)} />
          </div>
        </header>

        {notice && (
          <div className="px-4 pt-4 sm:px-6">
            <div
              role={notice.tone === "error" ? "alert" : "status"}
              className={cn(
                "mx-auto flex w-full max-w-3xl flex-wrap items-center justify-between gap-3 rounded-xl border bg-night-1 p-3 text-caption",
                notice.tone === "error" ? "border-bad/40" : "border-sand-2/30",
              )}
            >
              <p className={cn("min-w-0 [overflow-wrap:anywhere]", notice.tone === "error" ? "text-bad" : "text-sand-0")}>{notice.message}</p>
              <div className="flex items-center gap-1">
                {notice.action && (
                  <IconButton label={notice.action.label} icon={<Undo2 aria-hidden="true" className="size-5" />} onClick={notice.action.run} />
                )}
                <IconButton label="Dismiss" icon={<X aria-hidden="true" className="size-5" />} onClick={() => setNotice(null)} />
              </div>
            </div>
          </div>
        )}

        {(noKeys || apiDown) && (
          <div className="px-4 pt-4 sm:px-6">
            <Card role="alert" className="mx-auto grid w-full max-w-3xl gap-2 border-bad/40 p-4">
              <p className="text-base font-bold">{apiDown ? "Prophet isn't running" : "Prophet needs a model key"}</p>
              <p className="text-caption text-sand-1">
                {apiDown
                  ? "Start the Prophet server, then reload this page."
                  : "Prophet cannot run yet: no model key is set. Ask the person who set up this app to add one, then reload."}
              </p>
              {noKeys && (
                <details className="text-caption text-sand-1">
                  <summary className="inline-flex min-h-10 cursor-pointer items-center text-sand-2 hover:text-sand-0 sm:min-h-0">Details</summary>
                  <p className="pt-1">Technical detail: add your NVIDIA key to the .env file in the project folder, then restart the server.</p>
                </details>
              )}
            </Card>
          </div>
        )}

        {pollState !== null && (
          <div className="px-4 pt-4 sm:px-6">
            <Card role="alert" className="mx-auto grid w-full max-w-3xl gap-1 border-bad/40 p-4">
              <p className="text-caption text-sand-0">
                {pollState === "gone"
                  ? "This round no longer exists. Choose another from the list."
                  : "Lost contact with Prophet. Retrying every few seconds. Progress will update when the connection is back."}
              </p>
            </Card>
          </div>
        )}

        {inNotebook ? (
          <main className="min-h-0 flex-1 overflow-hidden">
            <NotebookView
              key={selectedNotebookId}
              offlineReason={offlineReason}
              notebookId={selectedNotebookId}
              tools={tools}
              onChanged={refreshList}
              onError={showError}
              onNotice={(message) => setNotice({ id: Date.now(), message, tone: "info", ttlMs: 5000 })}
              models={catalog.selectable}
              catalogStatus={catalog.status}
              model={model}
              onSelectModel={chooseModel}
              onRecordedModel={setNotebookModel}
              onOpenSettings={() => setSettingsOpen(true)}
              onOpenNotebook={openForked}
            />
          </main>
        ) : (
          <main
            ref={scroller}
            onScroll={(e) => {
              const el = e.currentTarget;
              stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
            }}
            className="min-h-0 flex-1 overflow-y-auto"
          >
            <div className="mx-auto grid w-full max-w-3xl grid-cols-1 gap-6 px-4 py-6 sm:px-6">
              {selectedId === null ? (
                <section aria-label="Start" className="grid gap-8 pt-6 sm:pt-14">
                  <div className="grid gap-3">
                    <h2 className="font-display text-3xl leading-tight font-semibold text-balance sm:text-4xl">What would you like to work on?</h2>
                    <p className="text-base text-sand-1">
                      Start a notebook to add spreadsheets and ask questions about them, or ask a quick forecast below.
                    </p>
                    <div>
                      <Button onClick={() => void newNotebook()}>
                        <Plus aria-hidden="true" className="size-4" />
                        Notebook
                      </Button>
                    </div>
                  </div>
                  <ul className="grid gap-3 sm:grid-cols-2" aria-label="Quick actions">
                    <QuickCard
                      icon={<Upload aria-hidden="true" className="size-4" />}
                      title="Forecast from files"
                      body="Add a spreadsheet or a whole folder, then ask for the next period."
                      onClick={() => fileInput.current?.click()}
                    />
                    <QuickCard
                      icon={<BookOpen aria-hidden="true" className="size-4" />}
                      title="Work in a notebook"
                      body="Keep files together and ask follow-up questions over time."
                      onClick={() => void newNotebook()}
                    />
                    <QuickCard
                      icon={<BarChart3 aria-hidden="true" className="size-4" />}
                      title={SKILLS[1].title}
                      body={SKILLS[1].description}
                      onClick={() => setDraft(SKILLS[1].prompt)}
                    />
                    <QuickCard
                      icon={<ScanSearch aria-hidden="true" className="size-4" />}
                      title={SKILLS[2].title}
                      body={SKILLS[2].description}
                      onClick={() => setDraft(SKILLS[2].prompt)}
                    />
                  </ul>
                </section>
              ) : current ? (
                <Turn
                  key={current.id}
                  mission={current}
                  tools={tools}
                  runs={runs}
                  onAnswered={refresh}
                  // A failed quick answer is tried again as a quick answer, not as a full forecast run.
                  onRetry={(g, ids) =>
                    void (isQuickRun(current.budget) ? startQuick(g) : start(g, ids)).catch((err) =>
                      showError(errorMessage(err, "Couldn't start the forecast. Try again.")),
                    )
                  }
                  checkpoint={{
                    onFork: () => forkForecast(current),
                    onRewind: () => rewindForecast(current),
                    rewindBlocked: isWorking(current.status) || current.status === "waiting_user" ? "Rewind is off while Prophet is working. Press Stop first." : null,
                  }}
                  models={catalog.selectable}
                  onRerun={(modelId) =>
                    void (
                      isQuickRun(current.budget)
                        ? startQuick(current.goal, modelId ?? undefined)
                        : start(current.goal, (current.datasets ?? []).map((d) => d.id), modelId ?? undefined)
                    ).catch((err) =>
                      showError(errorMessage(err, "Couldn't start the forecast. Try again.")),
                    )
                  }
                  onFollowUp={(t) => setDraft(`${t}\n\nThis follows my earlier question: ${plainGoal(current.goal)}`)}
                  onQuote={(q) => setDraft(`About this passage of your answer to my earlier question (${plainGoal(current.goal)}): “${q}”\n\n`)}
                  onEdit={(g, ds) => {
                    setDraft(g);
                    // The files come back as attachments, so the person can see them and send them again.
                    setAttachments((prev) => [
                      ...prev,
                      ...ds.map((d) => ({ key: `att-${++attachSeq.current}`, name: d.name, status: "ready" as const, datasetId: d.id })),
                    ]);
                  }}
                />
              ) : (
                <p role="status" className="flex items-center gap-2 text-base text-sand-1">
                  <Spinner /> Loading
                </p>
              )}
            </div>
          </main>
        )}

        {!inNotebook && (
          <div className={cn("border-t border-sand-2/15 bg-night-0 px-4 pt-3 pb-3 sm:px-6")}>
            <div className="mx-auto w-full max-w-3xl">
              {temporary && (
                <p className="mb-2 flex items-center gap-1.5 px-1 text-caption text-sand-1">
                  <EyeOff aria-hidden="true" className="size-3.5 shrink-0" />
                  Temporary chat: not kept in your history or search, and deleted 24 hours after it ends.
                </p>
              )}
              <Composer
                key={composerDraftKey({ notebookId: null, missionId: selectedId })}
                draftKey={composerDraftKey({ notebookId: null, missionId: selectedId })}
                stopNote={stopNote(stopAsked !== null && stopAsked === selectedId, current?.status ?? "")}
                suggestQuick={!quickAnswer && readyDatasetIds().length === 0 ? () => setQuickAnswer(true) : undefined}
                onSend={(text) => (quickAnswer && readyDatasetIds().length === 0 ? startQuick(text) : start(text, readyDatasetIds()))}
                quick={{
                  attachments,
                  tools: Object.values(tools),
                  skills: SKILLS,
                  onRemoveAttachment: removeAttachment,
                  onRetryAttachment: retryAttachment,
                  onAddFiles: addAttachments,
                  onOpenFiles: () => fileInput.current?.click(),
                  onOpenFolder: () => folderInput.current?.click(),
                }}
                busy={sending}
                blockedReason={blockedReason}
                working={current !== null && (isWorking(current.status) || current.status === "waiting_user")}
                onStop={() => void stopForecast()}
                stopping={stopping}
                footer={
                  <>
                    <TemporaryToggle on={temporary} onChange={setTemporary} />
                    <QuickAnswerToggle on={quickAnswer} onChange={setQuickAnswer} disabled={attachments.length > 0} />
                    <ToolsToggle off={offTools} onChange={setOffTools} disabled={quickAnswer} />
                    <PlanFirstToggle on={planFirst} onChange={setPlanFirst} disabled={quickAnswer} />
                    <ApproveActionsToggle on={approveActions} onChange={setApproveActions} disabled={quickAnswer} />
                    <ComposerControls
                      models={catalog.selectable}
                      catalogStatus={catalog.status}
                      selected={model}
                      onSelect={chooseModel}
                      onOpenSettings={() => setSettingsOpen(true)}
                    />
                  </>
                }
                initial={draft}
                placeholder={
                  quickAnswer && attachments.length === 0
                    ? "Ask for a current figure or fact"
                    : selectedId === null
                      ? "Describe a quick forecast"
                      : "Describe another forecast"
                }
              />
            </div>
          </div>
        )}
      </div>

      {activityHidden ? (
        <div className="hidden w-12 shrink-0 flex-col items-center border-l border-sand-2/20 py-2 lg:flex" inert={navOpen}>
          <IconButton label="Show activity" icon={<PanelRight aria-hidden="true" className="size-5" />} onClick={() => setActivityHidden(false)} />
        </div>
      ) : (
        <aside
          aria-label="Activity"
          style={{ width: right.width }}
          className={cn("relative hidden shrink-0 flex-col border-l border-sand-2/20 bg-night-1/50 lg:flex", right.dragging && "select-none")}
          inert={navOpen}
        >
          <ResizeHandle label="Resize the activity panel" side="right" width={right.width} min={right.min} max={right.max} dragging={right.dragging} handle={right.handle} />
          <ActivityPanel
            target={inNotebook && selectedNotebookId ? { kind: "notebook", id: selectedNotebookId } : selectedId ? { kind: "mission", id: selectedId } : null}
            onClose={() => setActivityHidden(true)}
          />
        </aside>
      )}

      {/* Hidden pickers behind the composer's + menu and the start-screen cards. Folders use the browser's folder picker. */}
      <input
        ref={fileInput}
        type="file"
        multiple
        className="hidden"
        onChange={(e) => {
          addAttachments(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      <input
        ref={folderInput}
        type="file"
        multiple
        className="hidden"
        {...({ webkitdirectory: "" } as Record<string, string>)}
        onChange={(e) => {
          addAttachments(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />

      <CommandPalette
        onOpenForecast={openMission}
        onOpenNotebook={openNotebook}
        onNewNotebook={() => void newNotebook()}
        onNewForecast={newForecast}
        onOpenSettings={() => setSettingsOpen(true)}
      />

      <ShortcutSheet />

      <SettingsModal
        open={settingsOpen}
        onClose={closeSettings}
        onDataChanged={() => {
          setSelectedId(null);
          setSelectedNotebookId(null);
          refreshList();
          api.health().then(setHealth).catch(() => undefined);
          catalog.reload();
        }}
      />
    </div>
  );
}

// Start-screen action card: an icon, a short title and one line of help. The whole card is the button.
function QuickCard({ icon, title, body, onClick }: { icon: ReactNode; title: string; body: string; onClick: () => void }) {
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        className="group grid h-full min-h-28 w-full content-start gap-2 rounded-xl border border-sand-2/25 bg-night-1 p-4 text-left transition-colors hover:border-ember/60 hover:bg-night-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ember"
      >
        <span className="grid size-8 place-items-center rounded-lg bg-ember-soft text-ember">{icon}</span>
        <span className="text-base font-semibold text-sand-0">{title}</span>
        <span className="text-caption text-sand-1">{body}</span>
      </button>
    </li>
  );
}
