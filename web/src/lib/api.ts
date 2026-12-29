import type { PanelSeries } from "./panelSeries";

import type { ImpactMapData } from "../components/ImpactMapModel";
import type { BudgetChoice } from "./budgetChoices";
import type { RunCost } from "./usageCost";
import { nextOffsetOf, pagePath, type PageRequest } from "./paging.ts";
export type EventRow = { seq: number; kind: string; payload: Record<string, unknown>; ts: number };

export type StepRow = { idx: number; name: string; status: string; output: any };

export type QuestionSpec = {
  question: string;
  header: string;
  multiSelect: boolean;
  options: { label: string; description: string }[];
};

export type OpenQuestion = { id: string; tool_key: string; payload: { questions: QuestionSpec[] } };

// A question the person has answered (or skipped). answers is keyed by each question's header.
export type AnsweredQuestion = {
  id: string;
  payload: { questions: QuestionSpec[] };
  answers: Record<string, string | string[]>;
  answered: number | null;
};

// A file the person attached to a quick forecast.
export type DatasetRef = { id: string; name: string; bytes: number };

export type OutcomeReason = {
  code: string;
  user_reason: string;
  next_step: string;
  checks?: { name: string; plain: string }[];
  figures?: string[];
  figures_label?: string;
  which?: string | null;
  // What the provider said when the language model service failed (redacted by the server).
  detail?: string;
};
export type MissionOutcome = {
  status: string;
  reasons: OutcomeReason[];
  developer: { status?: string; stop_reason?: string | null; reason?: string | null; contract_failures?: string[] };
};

export type Mission = {
  id: string;
  // Notes the person sent while the run worked, oldest first (see /api/missions/{id}/notes).
  notes?: RunNote[];
  // Set when the question was asked inside a notebook; null for a quick forecast.
  notebook_id?: string | null;
  goal: string;
  status: string;
  // A stop was asked for; the run may still be finishing its step.
  cancel_requested?: boolean;
  budget: Record<string, unknown>;
  answer: any;
  // The answer text while the model is still writing it. Null once the stored answer is in place.
  draft?: string | null;
  // Named reasons the mission stopped short, in plain words. developer holds the planner's own text for debugging only.
  outcome?: MissionOutcome;
  // The latest status line from the runtime: checklist counts, the next item and elapsed seconds.
  progress?: { step: number; tool_calls: number; elapsed_s: number; checklist_done: number; checklist_total: number; next: string | null } | null;
  events: EventRow[];
  steps: StepRow[];
  questions: OpenQuestion[];
  answered_questions: AnsweredQuestion[];
  datasets: DatasetRef[];
  // The choices offered at a checkpoint whose token budget is used up; empty for every other stop.
  budget_choices?: BudgetChoice[];
};

// A panel backtest's summary, and one page of its entities (best model and MASE per model). Measured on saved history.
export type PanelSummary = {
  step: number;
  entities: number;
  models: string[];
  horizon: number | null;
  origins: number | null;
  season: number | null;
  overall: Record<string, number>;
  wins: Record<string, number>;
  best_overall: string | null;
  coverage_80: Record<string, number>;
  reading: string | null;
  basis: string | null;
};
// One window of a single-series backtest: TimesFM's MASE against the best simple rule on that window, and the share of its
// points inside the 80 percent range. Measured on saved history; a null score means the window could not be scored.
export type BacktestWindow = {
  origin: number;
  window_end: number;
  window_end_date: string | null;
  timesfm_mase: number | null;
  best_baseline_mase: number | null;
  timesfm_wins: boolean | null;
  coverage_80: number | null;
};
// A stored forecast in this mission, and whether its 10 to 90 percent band can be checked against actuals.
// data_quality: what was wrong with the history the forecast was made from; empty when there was nothing to report.
// source: "delivered" is the band the answer delivers (forecast_report); "timesfm" is the raw model output, the fallback.
export type ForecastSource = "delivered" | "timesfm";
export type StoredForecast = {
  step: number;
  source: ForecastSource;
  horizon: number;
  checkable: boolean;
  reason: string | null;
  data_quality: string[];
};
// A stored forecast checked from the actuals that have arrived in its source run since it was made. Not tracked when the
// source cannot give aligned actuals; reason says why.
export type TrackedForecast = {
  step: number;
  source: ForecastSource;
  horizon: number;
  tracked: boolean;
  reason: string | null;
  new_steps: number;
  drift: DriftCheck | null;
};
// The band check of one forecast against the actuals so far. Counts are over the steps that have happened.
export type DriftCheck = {
  horizon: number;
  matured: number;
  breaches: number;
  above: number;
  below: number;
  expected_share: number;
  breach_share: number | null;
  verdict: "too_early" | "in_band" | "too_narrow" | "too_wide";
  p_value: number | null;
  reading: string;
};
export type BacktestWindowBlock = {
  step: number;
  series: string | null;
  horizon: number | null;
  best_baseline: string | null;
  windows: BacktestWindow[];
  windows_total: number;
  wins: number;
  coverage_80: number | null;
  verdict: string | null;
};
export type PanelEntityPage = {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  sort: string;
  order: "asc" | "desc";
  models: string[];
  rows: { entity: string; best_model: string | null; mase: Record<string, number | null> }[];
};

export type MissionRow = { id: string; goal: string; title: string; status: string; created: number; updated: number; pinned: boolean };
export type SideMission = { id: string; goal: string; status: string; answer: string; created: number; parent_mission_id: string; root_mission_id: string; notified_at: number | null };

export type ToolInfo = { name: string; title: string; activity: string; description: string; summary?: string; group?: string; usage?: string; command?: string; visibility?: "user" | "agent" };

// An analysis playbook the person can invoke with "/". The body is read only when the chip is opened.
export type SkillInfo = { name: string; title: string; summary: string; group?: string; usage?: string; command?: string; visibility?: "user" | "agent" };
export type SkillDetail = SkillInfo & { body: string };

export type ArtifactFile = { path: string; sha256: string; bytes: number };

export type ArtifactRun = {
  run_id: string;
  files: ArtifactFile[];
  history?: number[];
  forecast: {
    config: Record<string, unknown> | null;
    point: number[] | null;
    q10: number[] | null;
    q50: number[] | null;
    q90: number[] | null;
    // A name per forecast period when the API gives one (for example "December quarter 2026 (Oct to Dec)"); null when not.
    periods?: (string | null)[] | null;
    // Present when a dated history is too short to backtest the asked horizon. The forecast is still delivered.
    history_note?: string | null;
    // Where the series came from: a named source, user-supplied, synthetic, or "source not recorded".
    provenance_label?: string | null;
  } | null;
  // A panel run: one chart-ready series per entity, so the results view can draw any of them.
  panel_series?: PanelSeries[];
};

export type SourceStatus = "profiling" | "ready" | "needs_attention" | "failed";

export type SheetCard = {
  sheet: string | null;
  rows: number;
  header_row?: number | null;
  columns: string[];
  columns_omitted: number;
  issues: string[];
  layout_hints: string[];
};

export type SourceCard = {
  sheets: SheetCard[];
  hidden_sheets?: string[];
  sheets_not_profiled?: string[];
} | null;

export type Source = {
  id: string;
  notebook_id: string;
  dataset_id: string;
  name: string;
  sha256: string;
  bytes: number;
  status: SourceStatus;
  card: SourceCard;
  error: string | null;
  included: boolean;
  removed: boolean;
  created: number;
  duplicate?: boolean;
};

export type KeptTable = {
  id: string;
  name: string;
  description: string;
  version: number;
  rows: number;
  columns: string[];
  sha256: string;
  created: number;
  turn_id: string | null;
};

export type TurnRow = {
  cancel_requested?: boolean;
  id: string;
  seq: number;
  goal: string;
  status: string;
  created: number;
  updated: number;
  answer: any;
  // The catalog model this question was sent with; null when it used the default chain.
  model?: string | null;
  // "quick" for a quick answer (one search and one reply); absent for a full run.
  mode?: string | null;
};
export type FetchedFile = { id: string; name: string; bytes: number; created: number; source: string | null; refreshable: boolean };

export type RunNote = { id: number; ts: number; text: string; delivered: number | null };

export type NotebookUnchanged = { unchanged: true; version: string };

export type Notebook = {
  id: string;
  version?: string;
  title: string;
  instructions: string;
  archived: boolean;
  created: number;
  updated: number;
  sources: Source[];
  tables: KeptTable[];
  turns: TurnRow[];
};

// What a notebook may share (A7-12). providers: null means every configured provider may receive its data.
export type ProviderState = { name: string; label: string; enabled: boolean; ready: boolean };
// paid_search: the notebook may use the owner's paid search keys. Off unless the owner turns it on.
export type NotebookSharing = { web_research: boolean; paid_search: boolean; providers: string[] | null; available: ProviderState[] };

// One page of a paged list: the rows, and where the next page starts (null when this is the last).
export type Page<T> = { items: T[]; nextOffset: number | null };

export type NotebookRow = {
  id: string;
  title: string;
  pinned: boolean;
  created: number;
  updated: number;
  turns: number;
  sources: number;
  status: string | null;
};

// One page of a list the API pages (see lib/paging.ts). Works with a paged body, a bare list with X-Next-Offset, and an unpaged list.
async function pageOf<T>(path: string, page: PageRequest): Promise<Page<T>> {
  const res = await fetch(pagePath(path, page), { cache: "no-store", headers: { "Content-Type": "application/json" } });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON: keep the status text */
    }
    throw new ApiError(detail, res.status);
  }
  const body: unknown = await res.json();
  const items = Array.isArray(body)
    ? (body as T[])
    : body && typeof body === "object" && Array.isArray((body as { items?: unknown }).items)
      ? ((body as { items: T[] }).items)
      : [];
  return { items, nextOffset: nextOffsetOf(body, res.headers) };
}

// An error from the API with its HTTP status, so a poller can stop on 404 or 410 (isGone in format.ts).
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function send<T>(path: string, init: RequestInit): Promise<T> {
  // no-store: mission state must never come from a stale HTTP cache entry (a dev port reused by another app caused this).
  const res = await fetch(path, { ...init, cache: "no-store" });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON: keep the status text */
    }
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return null as T;    // No Content: a delete
  return (await res.json()) as T;
}

function req<T>(path: string, init?: RequestInit): Promise<T> {
  return send<T>(path, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) } });
}

export type SearchHit = {
  kind: "forecast" | "notebook" | "notebook_turn";
  id: string;
  notebook_id: string | null;
  title: string;
  turn?: string;
  snippet: string;
  updated: number;
  status?: string;
  archived: boolean;
};
export type Feedback = { rating: "up" | "down"; reason: string; note: string; at: number };
// A passage of an answer someone marked as wrong. Separate from the rating: an answer can be helpful and still have a wrong line.
export type AnswerFlag = { id: number; quote: string; note: string; at: number };
export type NeedsYouItem = { id: string; notebook_id: string | null; title: string; notebook_title: string | null; updated: number; reason?: "question" | "paused" | "budget" };
export type RunTimeStats = { runs: number; median_s: number | null; p90_s: number | null };
export type SameQuestionRun = { id: string; status: string; created: number; model: string | null; answer: string };
export type SavedPrompt = { id: string; title: string; body: string; placeholders: string[]; created: number; updated: number; uses: number; last_used: number | null };
export type Overview = {
  days: number;
  runs: number;
  outcome: Record<string, number>;
  kinds: { quick: number; full: number };
  answered_share: number | null;
  per_day: { day: string; runs: number }[];
  run_time: { full: RunTimeStats; quick: RunTimeStats };
  feedback: { up: number; down: number; down_reasons: Record<string, number>; flags?: number };
  failures: { reason: string; runs: number }[];
  tokens: { provider: string; model: string; calls: number; tokens: number }[];
};
export type RunUsage = {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  by_model: { provider: string; model: string; calls: number; prompt_tokens: number; completion_tokens: number }[];
  // An estimate from the owner's prices; see lib/usageCost.ts.
  cost?: RunCost;
};
export type UsagePrice = { currency: string; input_per_million: number; output_per_million: number; at: string };
export type UsagePrices = { prices: Record<string, UsagePrice>; currencies: string[] };
export type Suggestions = { suggestions: string[]; source: "rules" | "model" | "none"; pending: boolean };

// The stored text a citation span names (roadmap item 8). ok false carries the reason in note: no page, an ambiguous hash, or a
// range outside the stored text.
export type ResearchSpan = {
  ok: boolean;
  span: string;
  note?: string;
  url?: string | null;
  final_url?: string | null;
  title?: string;
  kind?: "passage" | "table";
  text?: string;
  before?: string;
  after?: string;
  locator?: string;
  row_count?: number;
  columns?: string[];
  rows?: string[][];
  rows_omitted?: number;
};

export const api = {
  researchSpan: (span: string) => req<ResearchSpan>(`/api/research/span?span=${encodeURIComponent(span)}`),
  impactMap: (missionId: string) => req<ImpactMapData>(`/api/missions/${encodeURIComponent(missionId)}/impact-map`),
  search: (q: string) => req<{ q: string; terms?: string[]; results: SearchHit[] }>(`/api/search?q=${encodeURIComponent(q)}`),
  feedback: (missionId: string) =>
    req<{ feedback: Feedback | null; reasons: string[]; flags: AnswerFlag[] }>(`/api/missions/${missionId}/feedback`),
  addFlag: (missionId: string, quote: string, note = "") =>
    req<AnswerFlag>(`/api/missions/${missionId}/flags`, { method: "POST", body: JSON.stringify({ quote, note }) }),
  removeFlag: (missionId: string, flagId: number) =>
    req<{ removed: number }>(`/api/missions/${missionId}/flags/${flagId}`, { method: "DELETE" }),
  sendFeedback: (missionId: string, rating: "up" | "down" | "clear", reason = "", note = "") =>
    req<Feedback>(`/api/missions/${missionId}/feedback`, { method: "POST", body: JSON.stringify({ rating, reason, note }) }),
  createQuickAnswer: (goal: string, model?: string, temporary = false) =>
    req<{ id: string }>("/api/quick-answers", {
      method: "POST",
      body: JSON.stringify({ goal, ...(model ? { model } : {}), ...(temporary ? { temporary } : {}) }),
    }),
  createNotebookQuickAnswer: (notebookId: string, goal: string, model?: string) =>
    req<{ id: string; seq: number }>(`/api/notebooks/${notebookId}/quick-answers`, {
      method: "POST",
      body: JSON.stringify({ goal, ...(model ? { model } : {}) }),
    }),
  fetchedFiles: (missionId: string) => req<{ fetched: FetchedFile[] }>(`/api/missions/${missionId}/fetched`),
  refreshDataset: (datasetId: string) => req<DatasetRef & { created: number; refreshed_from: string }>(`/api/datasets/${datasetId}/refresh`, { method: "POST" }),
  runNotes: (missionId: string) => req<{ notes: RunNote[] }>(`/api/missions/${missionId}/notes`),
  addRunNote: (missionId: string, text: string) =>
    req<RunNote>(`/api/missions/${missionId}/notes`, { method: "POST", body: JSON.stringify({ text }) }),
  editRunNote: (missionId: string, noteId: number, text: string) =>
    req<RunNote>(`/api/missions/${missionId}/notes/${noteId}`, { method: "PATCH", body: JSON.stringify({ text }) }),
  withdrawRunNote: (missionId: string, noteId: number) =>
    req<{ withdrawn: number }>(`/api/missions/${missionId}/notes/${noteId}`, { method: "DELETE" }),
  overview: (days = 30) => req<Overview>(`/api/stats/overview?days=${days}`),
  runUsage: (missionId: string) => req<RunUsage>(`/api/missions/${missionId}/usage`),
  // The owner's price per million tokens for each model. A null input and output price clears that model's price.
  usagePrices: () => req<UsagePrices>("/api/usage/prices"),
  setUsagePrice: (body: { model: string; currency?: string; input_per_million: number | null; output_per_million: number | null }) =>
    req<UsagePrices>("/api/usage/prices", { method: "PUT", body: JSON.stringify(body) }),
  prompts: () => req<{ prompts: SavedPrompt[] }>("/api/prompts"),
  savePrompt: (title: string, body: string) => req<SavedPrompt>("/api/prompts", { method: "POST", body: JSON.stringify({ title, body }) }),
  patchPrompt: (id: string, patch: { title?: string; body?: string; used?: boolean }) =>
    req<SavedPrompt>(`/api/prompts/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
  deletePrompt: (id: string) => send<null>(`/api/prompts/${id}`, { method: "DELETE" }),
  sameQuestion: (missionId: string) => req<{ runs: SameQuestionRun[] }>(`/api/missions/${missionId}/same-question`),
  needsYou: () => req<{ items: NeedsYouItem[] }>("/api/needs-you"),
  runTime: () => req<RunTimeStats>("/api/stats/run-time"),
  suggestions: (missionId: string) => req<Suggestions>(`/api/missions/${missionId}/suggestions`),
  health: () => req<{ ok: boolean; nim_keys_configured: boolean }>("/api/health"),
  tools: () => req<ToolInfo[]>("/api/tools"),
  skills: () => req<SkillInfo[]>("/api/skills"),
  skill: (name: string) => req<SkillDetail>(`/api/skills/${encodeURIComponent(name)}`),
  missions: (limit = 200) => req<MissionRow[]>(`/api/missions?limit=${limit}`),
  // A page of quick forecasts. A bare list carries its next offset in X-Next-Offset; "Show more" stays hidden without one.
  missionsPage: (page: PageRequest): Promise<Page<MissionRow>> => pageOf<MissionRow>("/api/missions", page),
  archiveMission: (id: string) => req<{ id: string }>(`/api/missions/${id}`, { method: "PATCH", body: JSON.stringify({ archived: true }) }),
  unarchiveMission: (id: string) => req<{ id: string }>(`/api/missions/${id}`, { method: "PATCH", body: JSON.stringify({ archived: false }) }),
  mission: (id: string, after = 0) => req<Mission>(`/api/missions/${id}?after=${after}`),
  panels: (id: string) => req<PanelSummary[]>(`/api/missions/${id}/panels`),
  backtests: (id: string) => req<BacktestWindowBlock[]>(`/api/missions/${id}/backtests`),
  forecasts: (id: string) => req<StoredForecast[]>(`/api/missions/${id}/forecasts`),
  tracked: (id: string) => req<TrackedForecast[]>(`/api/missions/${id}/drift/tracked`),
  driftCheck: (id: string, step: number, actuals: (number | null)[]) =>
    req<DriftCheck>(`/api/missions/${id}/drift`, { method: "POST", body: JSON.stringify({ step, actuals }) }),
  panelEntities: (id: string, step: number, q: { page: number; pageSize: number; sort: string; order: "asc" | "desc" }) =>
    req<PanelEntityPage>(
      `/api/missions/${id}/panels/${step}/entities?page=${q.page}&page_size=${q.pageSize}&sort=${encodeURIComponent(q.sort)}&order=${q.order}`,
    ),
  // The model id is sent only when one is selected, so the server default applies otherwise.
  createMission: (goal: string, datasetIds: string[] = [], model?: string, temporary = false, deniedTools: string[] = [], planFirst = false, approveActions = false) =>
    req<{ id: string }>("/api/missions", {
      method: "POST",
      body: JSON.stringify({
        goal,
        dataset_ids: datasetIds,
        ...(model ? { model } : {}),
        ...(temporary ? { temporary } : {}),
        ...(deniedTools.length > 0 ? { denied_tools: deniedTools } : {}),
        ...(planFirst ? { plan_first: true } : {}),
        ...(approveActions ? { approve_actions: true } : {}),
      }),
    }),
  renameMission: (id: string, title: string) => req<{ id: string }>(`/api/missions/${id}`, { method: "PATCH", body: JSON.stringify({ title }) }),
  pinMission: (id: string, pinned: boolean) => req<{ id: string }>(`/api/missions/${id}`, { method: "PATCH", body: JSON.stringify({ pinned }) }),
  deleteMission: (id: string) => req<{ id: string }>(`/api/missions/${id}`, { method: "DELETE" }),
  // Uploads a quick-chat file as a dataset. The name travels in a header, so it never appears in a URL.
  uploadDataset: (file: File) =>
    send<{ id: string; name: string; bytes: number }>("/api/datasets", {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) },
    }),
  answer: (questionId: string, answers: Record<string, string | string[]>) =>
    req<{ mission_id: string }>(`/api/questions/${questionId}/answer`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    }),
  artifacts: (id: string) => req<ArtifactRun[]>(`/api/missions/${id}/artifacts`),
  cancel: (missionId: string) => req<{ status: string }>(`/api/missions/${missionId}/cancel`, { method: "POST" }),
  // A checkpoint is a pause, not a failure: continue gives the work another part, answer-now writes what is established.
  continueMission: (missionId: string, model?: string) =>
    req<{ id: string; status: string }>(`/api/missions/${missionId}/continue`, {
      method: "POST",
      ...(model ? { body: JSON.stringify({ model }) } : {}),
    }),
  // An interrupted mission keeps its finished steps. Resume reads them back and continues; it does not repeat them.
  resumeMission: (missionId: string) => req<{ id: string; status: string }>(`/api/missions/${missionId}/resume`, { method: "POST" }),
  answerNow: (missionId: string) => req<{ id: string; status: string }>(`/api/missions/${missionId}/answer-now`, { method: "POST" }),

  settings: () => req<SettingsView>("/api/settings"),
  // Token usage per model for the composer's meter. Counts are prompt plus completion tokens summed.
  usage: () => req<UsageView>("/api/usage"),
  trackRecord: () => req<TrackRecord>("/api/track-record"),
  // The models a person may choose from. Read from /api/settings and normalised, so a malformed entry is dropped.
  modelCatalog: async () => readCatalog(await req<unknown>("/api/settings")),
  saveLimits: (patch: Partial<Record<SettingsSection, Record<string, number>>>) =>
    req<SettingsView>("/api/settings", { method: "PUT", body: JSON.stringify(patch) }),
  // Keys: masked values echoed back keep the stored key. Only newly typed keys are sent in full.
  saveProviderKeys: (provider: string, keys: string[]) =>
    req<SettingsView>("/api/settings", { method: "PUT", body: JSON.stringify({ providers: { [provider]: { keys } } }) }),
  setProviderEnabled: (provider: string, enabled: boolean) =>
    req<SettingsView>("/api/settings", { method: "PUT", body: JSON.stringify({ llm: { providers: { [provider]: { enabled } } } }) }),
  setModelEnabled: (model: string, enabled: boolean) =>
    req<SettingsView>("/api/settings", { method: "PUT", body: JSON.stringify({ llm: { models: { [model]: { enabled } } } }) }),
  // Token budgets for one model: prompt plus completion tokens summed per window. Null means no limit.
  setModelBudget: (modelId: string, budget: LlmBudget) =>
    req<SettingsView>("/api/settings", { method: "PUT", body: JSON.stringify({ llm: { budgets: { [modelId]: budget } } }) }),
  testKeys: (provider: string) =>
    req<{ provider: string; keys: KeyProbe[] }>(`/api/settings/test-keys?provider=${encodeURIComponent(provider)}`, { method: "POST" }),
  // Local inference (Ollama, vLLM, LLMFit). Slow work returns a job to poll.
  localStatus: (refresh = false) => req<LocalStatus>(`/api/local/status${refresh ? "?refresh=true" : ""}`),
  strataStatus: () => req<StrataStatus>("/api/local/strata"),
  localInstall: (runtime: LocalRuntime) => req<LocalJob>("/api/local/install", { method: "POST", body: JSON.stringify({ runtime }) }),
  localJob: (id: string) => req<LocalJob>(`/api/local/jobs/${encodeURIComponent(id)}`),
  localCancel: (id: string) => req<LocalJob>(`/api/local/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  ollamaStart: (context_length?: number) =>
    req<OllamaStatus>("/api/local/ollama/start", { method: "POST", body: JSON.stringify(context_length ? { context_length } : {}) }),
  ollamaStop: () => req<OllamaStatus>("/api/local/ollama/stop", { method: "POST" }),
  ollamaPull: (model: string) => req<LocalJob>("/api/local/ollama/pull", { method: "POST", body: JSON.stringify({ model }) }),
  ollamaDelete: (model: string) => req<OllamaStatus>("/api/local/ollama/delete", { method: "POST", body: JSON.stringify({ model }) }),
  vllmDownload: (model: string) => req<LocalJob>("/api/local/vllm/download", { method: "POST", body: JSON.stringify({ model }) }),
  vllmServe: (model: string, max_model_len?: number) =>
    req<LocalJob>("/api/local/vllm/serve", { method: "POST", body: JSON.stringify({ model, ...(max_model_len ? { max_model_len } : {}) }) }),
  vllmStop: () => req<VllmStatus>("/api/local/vllm/stop", { method: "POST" }),
  vllmDelete: (model: string) => req<VllmStatus>("/api/local/vllm/delete", { method: "POST", body: JSON.stringify({ model }) }),
  llmfit: (q: LlmfitQuery) => {
    const params = new URLSearchParams();
    Object.entries(q).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
    });
    return req<LlmfitResult>(`/api/local/llmfit?${params.toString()}`);
  },
  clearData: (confirm: string) => req<{ removed: Record<string, number> }>("/api/settings/clear-data", { method: "POST", body: JSON.stringify({ confirm }) }),

  notebooks: () => req<NotebookRow[]>("/api/notebooks"),
  // A page of notebooks. Works with a paged API (next_offset or X-Next-Offset) and with an unpaged one (no next page).
  notebooksPage: (page: PageRequest): Promise<Page<NotebookRow>> => pageOf<NotebookRow>("/api/notebooks", page),
  createNotebook: (title: string) =>
    req<Notebook>("/api/notebooks", { method: "POST", body: JSON.stringify({ title }) }),
  // With a version from the last poll, an unchanged notebook answers only { unchanged, version } (audit D8).
  notebook: (id: string, since?: string) =>
    req<Notebook | NotebookUnchanged>(`/api/notebooks/${id}${since ? `?since=${encodeURIComponent(since)}` : ""}`),
  // The raw file goes in the body and its name in a header, so a file name never appears in a URL.
  uploadSource: (notebookId: string, file: File) =>
    send<Source>(`/api/notebooks/${notebookId}/sources`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) },
    }),
  patchNotebook: (nid: string, body: { title?: string; instructions?: string; pinned?: boolean; archived?: boolean }) =>
    req<NotebookRow>(`/api/notebooks/${nid}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteNotebook: (nid: string) => req<{ id: string }>(`/api/notebooks/${nid}`, { method: "DELETE" }),
  notebookSharing: (nid: string) => req<NotebookSharing>(`/api/notebooks/${nid}/sharing`),
  setNotebookSharing: (nid: string, body: { web_research?: boolean; paid_search?: boolean; providers?: string[] | null }) =>
    req<NotebookSharing>(`/api/notebooks/${nid}/sharing`, { method: "PUT", body: JSON.stringify(body) }),
  patchSource: (notebookId: string, sourceId: string, body: { included?: boolean; removed?: boolean }) =>
    req<Source>(`/api/notebooks/${notebookId}/sources/${sourceId}`, { method: "PATCH", body: JSON.stringify(body) }),
  // The model id is sent only when one is selected, so the server default applies otherwise (as for quick forecasts).
  createTurn: (notebookId: string, goal: string, model?: string, approveActions = false, planFirst = false) =>
    req<{ id: string; seq: number }>(`/api/notebooks/${notebookId}/turns`, {
      method: "POST",
      body: JSON.stringify({
        goal,
        ...(model ? { model } : {}),
        ...(approveActions ? { approve_actions: true } : {}),
        ...(planFirst ? { plan_first: true } : {}),
      }),
    }),
  createSide: (parentId: string, goal: string, requestKey: string, model?: string) =>
    req<{ id: string; parent_mission_id: string }>(`/api/missions/${parentId}/sides`, {
      method: "POST", body: JSON.stringify({ goal, request_key: requestKey, ...(model ? { model } : {}) }),
    }),
  sideMissions: (rootId: string) => req<SideMission[]>(`/api/missions/${rootId}/sides`),
  // Fork and Rewind at a user message. A rewind hides the later questions (Undo brings them back until a question is sent);
  // a fork is a new notebook that starts from the point before the question. Both return the text to offer back as a draft.
  rewindTurn: (notebookId: string, turnId: string) =>
    req<RewindResult>(`/api/notebooks/${notebookId}/turns/${turnId}/rewind`, { method: "POST" }),
  forkTurn: (notebookId: string, turnId: string) =>
    req<ForkResult>(`/api/notebooks/${notebookId}/turns/${turnId}/fork`, { method: "POST" }),
  rewindMission: (missionId: string) => req<RewindResult>(`/api/missions/${missionId}/rewind`, { method: "POST" }),
  undoRewind: (rewindId: string) => req<{ rewind_id: string; restored: string[] }>(`/api/rewinds/${rewindId}/undo`, { method: "POST" }),
};

export type RewindResult = {
  rewind_id: string;
  notebook_id: string | null;
  to_turn_id: string;
  prefill: string;
  dropped: string[];
  tables_hidden: { name: string; version: number }[];
};
export type ForkResult = {
  notebook_id: string;
  title: string;
  forked_from: string;
  to_turn_id: string;
  prefill: string;
  copied_turns: number;
};

export type SettingsSection = "agent" | "context";

export type KeyStatus = "valid" | "invalid" | "untested";
export type ModelStatus = "verified" | "failed" | "untested";

// Result of POST /api/settings/test-keys. The status is also persisted server-side, so refetch settings afterwards.
export type KeyProbe = {
  slot: number;
  masked: string;
  status: KeyStatus;
  http_status: number | null;
  ok: boolean;
  error: string | null;
};

export type PoolKey = {
  slot: number;
  in_flight: number;
  sent_last_minute: number;
  per_minute: number;
  retired: boolean;
  retired_for_s: number;
  cooling: { model: string; for_s: number }[];
};

export type PoolView = { keys: PoolKey[]; demoted_models: { model: string; for_s: number }[]; in_flight: number };

export type ProviderKeyView = {
  slot: number;
  masked: string;
  status: KeyStatus;
  http_status: number | null;
  checked_at: string | null;
};

export type ProviderModelView = {
  id: string;
  label: string;
  enabled: boolean;
  status: ModelStatus;
  checked_at: string | null;
  // The stored result of one call bound to the planner's schema ("verified" or "failed"), or null when it was never made.
  planner_schema?: "verified" | "failed" | null;
  planner_schema_error?: string | null;
  // False for a local model its server is not offering right now (a vLLM model that is downloaded but not served).
  servable?: boolean;
};

export type LlmProviderView = {
  name: string;
  label: string;
  enabled: boolean;
  ready: boolean;
  endpoint: string | null;
  multi_key: boolean;
  key_hint: string;
  keys: ProviderKeyView[];
  models: ProviderModelView[];
  // A server on this machine (Ollama, vLLM): no keys; readiness follows the server.
  local?: boolean;
};

export type LlmBudget = { "1d": number | null; "7d": number | null; "30d": number | null };

export type LlmView = {
  providers: LlmProviderView[];
  // Typed for the contract; the settings screen does not display budgets yet.
  budgets?: Record<string, LlmBudget>;
  // Present only when the backend reports it. Shown as one line while providers are running requests.
  pool?: PoolView | null;
};

export type SettingsView = {
  llm: LlmView;
  agent: Record<string, number>;
  context: Record<string, number>;
  defaults: Record<SettingsSection, Record<string, number>>;
  bounds: Record<SettingsSection, Record<string, [number, number]>>;
  timesfm: { checkpoint: string; engine_installed: boolean };
  sandbox: {
    timeout_s: number;
    mem_mb: number;
    file_mb: number;
    memory_limit_enforced: boolean;
    isolation: string;
  };
  // null until the first walk of the data folder finishes (a cold walk of a large folder can take tens of seconds).
  data: { missions: number; notebooks: number; datasets: number; bytes: number | null };
  about: { name: string; clear_phrase: string };
  // The mission database on disk. Nothing in it is trimmed, so it grows with every run.
  database_bytes?: number;
};

// -- Model choice and token budgets (composer) --------------------------------------------------------------------------

export type ModelWindow = "1d" | "7d" | "30d";
export type WindowValues<T> = Record<ModelWindow, T>;

export type UsageModel = {
  id: string;
  provider: string;
  label: string;
  used: WindowValues<number>;
  // Null means no budget is set for that window.
  budget: WindowValues<number | null>;
  // ISO timestamps for when each window next resets.
  resets: WindowValues<string>;
};

export type UsageView = { models: UsageModel[] };

export type CatalogModel = {
  id: string;
  label: string;
  enabled: boolean;
  status: string;
  checked_at: string | null;
  servable: boolean;
  planner_schema: string | null;
  planner_schema_error: string | null;
};
export type CatalogProvider = { name: string; label: string; enabled: boolean; ready: boolean; models: CatalogModel[] };
export type ModelCatalog = { providers: CatalogProvider[] };

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

// Only object entries count. A bare string model (the older settings shape) has no enabled flag, so it is never selectable.
function readCatalog(raw: unknown): ModelCatalog {
  const providers = isRecord(raw) && isRecord(raw.llm) && Array.isArray(raw.llm.providers) ? raw.llm.providers : [];
  return {
    providers: providers.filter(isRecord).map((p) => {
      const models = Array.isArray(p.models) ? p.models : [];
      return {
        name: String(p.name ?? ""),
        label: String(p.label ?? p.name ?? ""),
        enabled: p.enabled === true,
        ready: p.ready === true,
        models: models
          .filter(isRecord)
          .map((m) => ({
            id: String(m.id ?? ""),
            label: String(m.label ?? m.id ?? ""),
            enabled: m.enabled === true,
            status: String(m.status ?? ""),
            checked_at: typeof m.checked_at === "string" ? m.checked_at : null,
            servable: m.servable !== false,
            planner_schema: typeof m.planner_schema === "string" ? m.planner_schema : null,
            planner_schema_error: typeof m.planner_schema_error === "string" ? m.planner_schema_error : null,
          }))
          .filter((m) => m.id !== ""),
      };
    }),
  };
}

// Each path segment is encoded on its own, so a space, "#", "?" or "%" in a file name reaches the file as written.
export function missionMarkdownUrl(missionId: string): string {
  return `/api/missions/${missionId}/export.md`;
}

export type TrackBucket = { n: number; coverage: number; mae: number; interval_score: number; base_n: number; base_mae: number | null };
export type TrackRecord = {
  recorded: Record<string, number>;
  recorded_since: string | null;
  scores: Record<string, Record<string, TrackBucket | number>>;
  observed_to: Record<string, string>;
  unscored_sources: Record<string, string>;
  scored_at: string | null;
  scored: boolean;
};

export function auditUrl(sinceUnix: number | null, format: "csv" | "json" = "csv", missionId?: string): string {
  const q = new URLSearchParams({ format });
  if (sinceUnix !== null) q.set("since", String(Math.floor(sinceUnix)));
  if (missionId) q.set("mission_id", missionId);
  return `/api/audit/events?${q.toString()}`;
}

export function notebookMarkdownUrl(notebookId: string): string {
  return `/api/notebooks/${notebookId}/export.md`;
}

export function artifactUrl(runId: string, path: string): string {
  const file = path.replace(/^out\//, "").split("/").map((segment) => encodeURIComponent(segment)).join("/");
  return `/api/artifacts/${encodeURIComponent(runId)}/${file}`;
}

export function tableDownloadUrl(notebookId: string, name: string, version?: number): string {
  const q = version ? `?version=${version}` : "";
  return `/api/notebooks/${notebookId}/tables/${encodeURIComponent(name)}/download${q}`;
}

export function reproBundleUrl(missionId: string): string {
  return `/api/missions/${missionId}/repro`;
}

export function sessionDataUrl(missionId: string): string {
  return `/api/missions/${encodeURIComponent(missionId)}/data`;
}

export function notebookDataUrl(notebookId: string): string {
  return `/api/notebooks/${encodeURIComponent(notebookId)}/data`;
}

export function datasetFileUrl(datasetId: string): string {
  return `/api/datasets/${encodeURIComponent(datasetId)}/file`;
}

// -- Local inference ---------------------------------------------------------------------------------------------------

export type LocalRuntime = "ollama" | "vllm" | "llmfit";

// Strata (the Strata desktop app's server): Prophet connects to it and never starts it. A window is the server's own report.
export type StrataModel = {
  id: string;
  context_length: number | null;
  max_output: number | null;
  loaded: boolean;
  input_modalities: string[];
};

export type StrataStatus = {
  state: "ok" | "unauthorised" | "down" | "error";
  endpoint: string;
  key_set: boolean;
  models: StrataModel[];
  reason: string;
  url_var: string;
  key_var: string;
};

export type LocalDevice = {
  os: string;
  os_version: string;
  arch: string;
  chip: string;
  memory_gb: number | null;
  gpu_backend: "metal" | "cuda" | "rocm" | "cpu";
  gpu_name: string | null;
  gpu_memory_gb: number | null;
  apple_silicon: boolean;
  wsl: boolean;
  package_managers: string[];
  tools: Record<string, string | null>;
  label: string;
};

export type InstallPlan = {
  runtime: LocalRuntime;
  method: string;
  steps: { label: string; command: string }[];
  runnable: boolean;
  reason: string | null;
  needs_admin: boolean;
  docs: string | null;
  notes: string[];
};

export type OllamaModel = { name: string; size_gb: number; parameter_size: string | null; quantization: string | null; family: string | null };
export type OllamaStatus = {
  installed: string | null;
  running: boolean;
  version: string | null;
  endpoint: string;
  managed: boolean;
  context_length: number | null;
  models: OllamaModel[];
  loaded: { name: string; size_gb: number; vram_gb: number; expires_at: string | null; context_length: number | null }[];
};
export type VllmStatus = {
  installed: string | null;
  running: boolean;
  starting: boolean;
  endpoint: string;
  served: string[];
  managed: boolean;
  model: string | null;
  max_model_len: number | null;
  models: { id: string; size_gb?: number; source?: string }[];
};
export type RuntimeView<T> = T & { plan: InstallPlan; version: string | null };

export type LocalJob = {
  id: string;
  key: string;
  kind: string;
  title: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  progress: number | null;
  detail: string;
  log: string[];
  started_at: number;
  finished_at: number | null;
  error: string | null;
  result: Record<string, unknown> | null;
  elapsed_s: number;
};

export type LocalStatus = {
  device: LocalDevice;
  runtimes: {
    ollama: RuntimeView<OllamaStatus>;
    vllm: RuntimeView<VllmStatus>;
    llmfit: RuntimeView<{ installed: string | null; running: null }>;
  };
  jobs: LocalJob[];
};

export type LlmfitQuery = {
  use_case?: string;
  runtime?: string;
  min_fit?: string;
  capability?: string;
  known_only?: boolean;
  q?: string;
  limit?: number;
};

export type FitModel = {
  name: string;
  publisher: string;
  known_publisher: boolean;
  params_b: number | null;
  parameter_count: string | null;
  category: string | null;
  use_case: string | null;
  fit: string;
  run_mode: string | null;
  runtime: string | null;
  score: number | null;
  score_parts: Record<string, number>;
  estimated_tps: number | null;
  memory_required_gb: number | null;
  memory_available_gb: number | null;
  utilization_pct: number | null;
  disk_size_gb: number | null;
  best_quant: string | null;
  context_length: number | null;
  capabilities: string[];
  release_date: string | null;
  is_moe: boolean;
  installed: boolean;
  ollama_tag: string | null;
  ollama_source: string | null;
  vllm_id: string | null;
  vllm_note: string | null;
  gguf_repos: string[];
  notes: string[];
};

export type LlmfitResult = {
  system: { cpu_name?: string; gpu_name?: string; total_ram_gb?: number; available_ram_gb?: number; gpu_vram_gb?: number; backend?: string; unified_memory?: boolean };
  models: FitModel[];
  elapsed_s: number;
  command: string;
};
