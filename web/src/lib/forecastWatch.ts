// Forecast watches: a saved forecast step the person follows. Adding twice is harmless; removing works.
// Each read checks the stored 10 to 90 range against the actuals its source run now holds (local files, no fetch).

export type WatchState = "waiting" | "inside" | "outside" | "unavailable";

export type ForecastWatch = {
  id: string;
  mission_id: string;
  step: number;
  added_at: string;
  state: WatchState | null;
  message: string | null;
  next_date: string | null;
  checked_at: string | null;
  notice: { state: WatchState; text: string; at: string } | null;
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON: keep the status text */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const listWatches = () => call<ForecastWatch[]>("/api/forecast-watches");

export const addWatch = (missionId: string, step: number) =>
  call<ForecastWatch>("/api/forecast-watches", { method: "POST", body: JSON.stringify({ mission_id: missionId, step }) });

export const removeWatch = (id: string) => call<{ removed: number }>(`/api/forecast-watches/${id}`, { method: "DELETE" });

const STATE_WORDS: Record<WatchState, string> = {
  waiting: "Waiting for data",
  inside: "Inside the range",
  outside: "Outside the range",
  unavailable: "Can't be watched",
};

export function stateWords(state: WatchState | null): string {
  return state ? STATE_WORDS[state] : "Not checked yet";
}
