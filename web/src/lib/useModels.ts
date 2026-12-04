import { useCallback, useEffect, useState } from "react";
import { api, type CatalogProvider } from "./api";

export type SelectableModel = { id: string; label: string; provider: string; providerLabel: string };

// A model can be chosen only when its provider is enabled and ready and the model itself is enabled.
export function selectableModels(providers: CatalogProvider[]): SelectableModel[] {
  return providers.flatMap((p) =>
    p.enabled && p.ready
      ? p.models.filter((m) => m.enabled && m.servable !== false).map((m) => ({ id: m.id, label: m.label, provider: p.name, providerLabel: p.label }))
      : [],
  );
}

export function useModelCatalog() {
  const [state, setState] = useState<{ status: "loading" | "ready" | "error"; providers: CatalogProvider[] }>({
    status: "loading",
    providers: [],
  });

  const reload = useCallback(() => {
    api
      .modelCatalog()
      .then((c) => setState({ status: "ready", providers: c.providers }))
      .catch(() => setState((s) => ({ status: "error", providers: s.providers })));
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  return { status: state.status, selectable: selectableModels(state.providers), reload };
}

const LAST_MODEL_KEY = "prophet.model";
const SESSION_MODELS_KEY = "prophet.sessionModels";
// The choices remembered per session are capped, so the stored map cannot grow without limit.
const MAX_SESSION_CHOICES = 200;

type SessionModels = Record<string, string>;

// The choices are per-browser conveniences. Storage can be blocked, so every access is guarded.
function readLastModel(): string | null {
  try {
    return localStorage.getItem(LAST_MODEL_KEY);
  } catch {
    return null;
  }
}

function writeLastModel(id: string): void {
  try {
    localStorage.setItem(LAST_MODEL_KEY, id);
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
}

function readSessionModels(): SessionModels {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(SESSION_MODELS_KEY) ?? "{}");
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return Object.fromEntries(Object.entries(parsed).filter((e): e is [string, string] => typeof e[1] === "string"));
    }
  } catch {
    /* unreadable or blocked: no per-session choices remembered */
  }
  return {};
}

function writeSessionModels(map: SessionModels): void {
  try {
    localStorage.setItem(SESSION_MODELS_KEY, JSON.stringify(map));
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
}

// Records a choice for one session, moving it to the end so the oldest choices are the ones dropped.
function rememberSessionChoice(map: SessionModels, key: string, id: string): SessionModels {
  const next = { ...map };
  delete next[key];
  next[key] = id;
  const keys = Object.keys(next);
  for (const old of keys.slice(0, Math.max(0, keys.length - MAX_SESSION_CHOICES))) delete next[old];
  return next;
}

// The model a quick forecast or a notebook turn recorded when it was started, or null when it used the default chain.
export function recordedModelOf(budget: Record<string, unknown> | null | undefined): string | null {
  return typeof budget?.model === "string" ? budget.model : null;
}

// The session the composer is showing. key is "c:<id>" for a quick forecast, "n:<id>" for a notebook, and null for a
// blank new session. recordedId is what the session recorded: a model id; null when the session exists and used the
// default chain; undefined when there is nothing to read yet (a blank session, or one still loading).
// fresh is true for a session that exists but has nothing recorded yet (a notebook with no questions): it starts like a blank one.
export type SessionScope = { key: string | null; recordedId: string | null | undefined; fresh?: boolean };

// The model for the next message. In a session it is the model that session uses: the person's own choice there, else
// the model the session recorded, else the default chain. Only a blank session (or a notebook with no questions yet)
// starts on the last model used. While a session is still loading nothing is shown, so the last model picked elsewhere
// never flashes as if this session ran it. A choice or record that is no longer selectable is skipped.
export function useSelectedModel(selectable: SelectableModel[], scope: SessionScope) {
  const { key, recordedId, fresh } = scope;
  const [choices, setChoices] = useState<SessionModels>(readSessionModels);
  const [lastId, setLastId] = useState<string | null>(readLastModel);

  const chosenId = key ? choices[key] : undefined;
  const loading = key !== null && recordedId === undefined && !fresh;
  const candidates = [chosenId, recordedId, key === null || fresh ? lastId : undefined];
  const model =
    candidates
      .map((id) => (id === undefined || id === null ? undefined : selectable.find((m) => m.id === id)))
      .find((m): m is SelectableModel => m !== undefined) ??
    (loading ? null : selectable[0] ?? null);

  const choose = useCallback(
    (id: string) => {
      writeLastModel(id);
      setLastId(id);
      if (key) {
        const next = rememberSessionChoice(choices, key, id);
        writeSessionModels(next);
        setChoices(next);
      }
    },
    [key, choices],
  );

  return { model, choose };
}
