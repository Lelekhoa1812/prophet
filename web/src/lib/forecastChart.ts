// Pure helpers for the forecast chart in Results.tsx: what the shaded band is called, the reading and alt text, and the
// chart's layout. Numbers are formatted by the caller, so this file imports nothing from the rest of lib.

export type Fmt = (v: number) => string;
export type BandConfig = Record<string, unknown> | null;

// Where the shaded band came from, read from the forecast's config. A band is called calibrated only when the config says
// so. A band widened for a short history and a raw model band are both unchecked against past forecasts.
export function bandSource(config: BandConfig): string {
  if (config?.band_source === "short_series_widened") {
    return "model band widened for a short history, not checked against past forecasts";
  }
  if (config?.band_source === "not_recorded") return "not recorded";
  if (config?.band_source === "pooled") return "band of the pooled model fitted on every series";
  if (config?.band_source === "pooled_blend") return "average of the pooled model's and TimesFM's bands";
  if (config?.band_source === "recentred") {
    return "TimesFM band moved to the simple rule's line, not checked around that line";
  }
  if (config?.band_source === "combination") {
    return `band of the weighted combination${heldText(config)}`;
  }
  if (config?.band_source === "checked" && share(config.band_coverage) !== null) {
    return `TimesFM band${heldText(config)}`;
  }
  if (config?.band_source !== "calibrated") return "raw TimesFM band, not yet checked against past forecasts";
  const c = share(config.band_coverage);
  return c === null ? "calibrated band" : `calibrated band (held-out coverage ${c}%)`;
}

// How often the band held on past windows, or nothing when that was not measured.
function heldText(config: BandConfig): string {
  const held = share(config?.band_coverage);
  if (held === null) return "";
  const n = config?.band_windows;
  const over = typeof n === "number" && n > 0 ? ` over ${n} past window${n === 1 ? "" : "s"}` : " in past windows";
  return ` (held ${held}% of outcomes${over}, aim 80%)`;
}

function share(c: unknown): string | null {
  if (typeof c !== "number" || !Number.isFinite(c)) return null;
  return (c <= 1 ? c * 100 : c).toFixed(1);
}

// "likely range" only for a band whose coverage was measured on past outcomes. Any other band is a model range.
export function bandLabel(config: BandConfig): string {
  if (config?.band_source === "combination") return share(config.band_coverage) === null ? "model range" : "likely range";
  return config?.band_source === "calibrated" ? "likely range" : "model range";
}

export function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// The figure's reading of the forecast, in words, for the caption and the alt text.
export function forecastReading(point: number[], q10: number[], q90: number[], config: BandConfig, fmt: Fmt): string {
  const n = Math.min(point.length, q10.length, q90.length);
  const band = bandLabel(config);
  const first = point[0];
  const last = point[n - 1];
  if (n === 1) return `The forecast is ${fmt(first)}. The ${band} is ${fmt(q10[0])} to ${fmt(q90[0])}.`;
  // The difference, not a relative change: "-5.1%" of an inflation rate read as a fall in prices (live, 2026-12-24).
  const change = last - first;
  const moved = change === 0 ? "" : ` (${change > 0 ? "up" : "down"} ${fmt(Math.abs(change))})`;
  return (
    `The forecast moves from ${fmt(first)} to ${fmt(last)} over ${n} periods${moved}. ` +
    `By the end, the ${band} is ${fmt(q10[n - 1])} to ${fmt(q90[n - 1])}.`
  );
}

// The pack's note when the history is too short to backtest the asked horizon. Empty when the history can be scored.
export function historyNote(fc: { history_note?: string | null } | null): string {
  const note = fc?.history_note;
  return typeof note === "string" ? note.trim() : "";
}

// How the chart names the series. An unrecorded source is not called the person's own data.
export function provenanceCaption(label: string | null | undefined): string {
  const text = typeof label === "string" ? label.trim() : "";
  if (!text || text === "source not recorded") return "Source not recorded";
  return text;
}

// Alt text for a chart picture. With forecast numbers it describes the forecast; without, it names the chart in words.
export function chartAltText(
  name: string,
  fc: { point: number[] | null; q10: number[] | null; q90: number[] | null; config: BandConfig } | null,
  fmt: Fmt,
): string {
  if (!fc?.point?.length || !fc.q10?.length || !fc.q90?.length) {
    const words = name.replace(/\.[^./]+$/, "").replace(/[-_]+/g, " ").trim();
    return `Chart: ${words || "untitled"}`;
  }
  return `Forecast chart. ${forecastReading(fc.point, fc.q10, fc.q90, fc.config, fmt)}`;
}

// The chart is drawn at 1 unit = 1 px of its real width, so its labels are this many pixels on any screen.
export const LABEL_PX = 12;

// Rough width of a label in px. Digits and punctuation in the UI font are about 0.6 em wide.
export function textWidth(text: string, fontSize: number): number {
  return text.length * fontSize * 0.6;
}

// The viewBox and margins for a chart that is `width` px wide. Before the width is measured (0) it uses its design width.
// The left margin is wide enough for the widest y tick label and the axis title beside it.
export function chartLayout(width: number, tickLabels: string[]) {
  const W = width > 0 ? Math.max(280, Math.round(width)) : 640;
  const H = Math.min(320, Math.max(220, Math.round(W * 0.5)));
  const widest = Math.max(0, ...tickLabels.map((l) => textWidth(l, LABEL_PX)));
  const padL = Math.max(56, Math.ceil(widest + 8 + 24));
  return { W, H, fontSize: LABEL_PX, padL, padR: 16, padT: 14, padB: 44 };
}
