// Formatting helpers for the console. Australian English, 24-hour clock, local time zone.

export function formatTime(unixSeconds: number): string {
  const d = new Date(unixSeconds * 1000);
  return d.toLocaleString("en-AU", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

// "just now", "5 min ago", "3 h ago", then a short date. Recognition beats a raw timestamp in a list.
export function relativeTime(unixSeconds: number, now = Date.now()): string {
  const diff = Math.max(0, now / 1000 - unixSeconds);
  if (diff < 45) return "just now";
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`;
  return new Date(unixSeconds * 1000).toLocaleDateString("en-AU", { day: "numeric", month: "short" });
}

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  return m > 0 ? `${m}:${String(s % 60).padStart(2, "0")}` : `0:${String(s).padStart(2, "0")}`;
}

export function shortHash(hex: string, keep = 12): string {
  return hex.length > keep ? `${hex.slice(0, keep)}…` : hex;
}

export function truncate(text: string, max = 280): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

// An error from the API carries its HTTP status (ApiError in api.ts). A 404 or 410 means the thing is gone (a notebook or a round
// deleted from another tab or by a cleanup); polling it again cannot succeed, so the pollers stop on it. A stale tab fired 500
// requests at a deleted notebook's activity before this (panel loop cleanup, 2026-12-06).
export function isGone(err: unknown): boolean {
  const status = (err as { status?: unknown } | null)?.status;
  return status === 404 || status === 410;
}

// A fetch that never reached the server rejects with the browser's own words ("Failed to fetch", "Load failed",
// "NetworkError when attempting to fetch resource."), which say nothing about what to do. Those, and any failure while the
// browser reports itself offline, read as a connection problem. A failed send keeps the draft (NotebookView.send).
const NETWORK_FAILURE = /^(?:failed to fetch|load failed|networkerror when attempting to fetch resource\.?|network request failed)$/i;
export const CONNECTION_LOST = "Can't reach Prophet. Check your connection and try again.";

export function errorMessage(err: unknown, fallback: string): string {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return CONNECTION_LOST;
  if (err instanceof TypeError && NETWORK_FAILURE.test(err.message.trim())) return CONNECTION_LOST;
  return err instanceof Error && err.message ? err.message : fallback;
}

// "values_per_series" -> "Values per series". Used only when a tool has no title of its own; code names never reach a screen.
export function humanise(name: string): string {
  const s = name.replace(/[_-]+/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : name;
}

export function formatNumber(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (a >= 1000) return Math.round(v).toLocaleString("en-AU");
  if (a >= 100) return v.toFixed(1);
  if (a >= 1) return v.toFixed(2);
  return v.toPrecision(3);
}

// A checklist item as the person reads it. The runtime's items end with the tool hint the planner needs, such as
// "(sandbox_python or inspect_data)"; that hint is for the model, so the console leaves it off.
export function readableStep(item: string): string {
  return item.replace(/\s*\([^()]*\)\s*$/, "").trim();
}

// The answer as plain text for a field that takes no formatting: no Markdown marks, a citation as "[1]", a link as its text
// followed by its address.
export function plainAnswer(md: string): string {
  return md
    .replace(/\[\[(\d{1,3})\]\]\([^)\s]+\)/g, "[$1]")
    .replace(/\[([^\]\n]+)\]\((https?:[^)\s]+)\)/g, "$1 ($2)")
    .replace(/(\*\*|__)(.+?)\1/g, "$2")
    .replace(/(^|[^*\w])[*_]([^*_\n]+)[*_](?=[^*\w]|$)/g, "$1$2")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\\\$/g, "$");
}
