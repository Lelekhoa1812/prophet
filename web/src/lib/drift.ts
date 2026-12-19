// Reading the drift check: turn the actuals box into the list the server expects, and say each verdict in plain words.
// Logic: one value per line or comma, in step order. A blank or "-" is a step that has not happened yet. Trailing blanks
// are ignored. A value that is not a finite number, or more values than the forecast has steps, is refused before sending.

export type ParsedActuals = { ok: true; values: (number | null)[] } | { ok: false; error: string };

// "1 step", "3 steps": the count of steps, singular for one.
export function stepCount(n: number): string {
  return n === 1 ? "1 step" : `${n} steps`;
}

// "3 steps ahead". A forecast with no steps says so in the same form, rather than "0 steps ahead".
export function horizonLabel(h: number): string {
  return h === 0 ? "no steps ahead" : `${stepCount(h)} ahead`;
}

// Which band a forecast is: the delivered one, or the raw TimesFM output used when no delivered band exists. Said in the
// panel so the person knows what the verdict is about.
export function sourceLabel(source: "delivered" | "timesfm"): string {
  return source === "delivered" ? "delivered band" : "TimesFM band";
}

const DECIMAL = /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i;

export function parseActuals(text: string, horizon: number): ParsedActuals {
  const tokens = text.split(/[\n,]/).map((t) => t.trim());
  while (tokens.length > 0 && tokens[tokens.length - 1] === "") tokens.pop();
  if (tokens.length === 0) return { ok: false, error: "Enter the actuals, one per step, in order." };
  if (tokens.length > horizon) {
    return { ok: false, error: `${tokens.length} values for a forecast of ${stepCount(horizon)}. Remove the extra values.` };
  }
  const values: (number | null)[] = [];
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (t === "" || t === "-") {
      values.push(null);
      continue;
    }
    // Decimal only: Number() also reads 0x10, 0b101 and 0o17 as numbers, which would put a wrong value into the check silently.
    const n = DECIMAL.test(t) ? Number(t) : Number.NaN;
    if (!Number.isFinite(n)) return { ok: false, error: `Step ${i + 1} is not a number: "${t}".` };
    values.push(n);
  }
  return { ok: true, values };
}

const LABELS: Record<string, string> = {
  too_narrow: "Band too narrow",
  too_wide: "Band too wide",
  in_band: "Consistent with the band",
  too_early: "Too early to judge",
};

export function verdictLabel(verdict: string): string {
  return LABELS[verdict] ?? "Unknown verdict";
}

// The p-value as a reader can take it: a value that rounds to zero is shown as below a thousandth, never as zero.
export function fmtPValue(p: number): string {
  return p < 0.001 ? "p < 0.001" : `p = ${p.toFixed(3)}`;
}

// One line for a forecast checked from its source run: how many of its steps have arrived, or why it is not tracked.
export function trackedReading(t: {
  tracked: boolean;
  reason: string | null;
  new_steps: number;
  horizon: number;
}): string {
  if (!t.tracked) return `Not tracked (${t.reason ?? "no reason recorded"})`;
  if (t.new_steps === 0) return "Tracked from the source run: no new actuals yet.";
  return `${t.new_steps} of ${stepCount(t.horizon)} arrived from the source run.`;
}

// Keeps only the newest request's answer. A check started before a change of forecast or actuals must not land after it
// and show against the wrong forecast.
export function latestOnly(): { start(): number; current(id: number): boolean } {
  let latest = 0;
  return {
    start: () => ++latest,
    current: (id: number) => id === latest,
  };
}

// What the drift card shows. Hidden only when the mission holds no stored forecast. When forecasts exist but none can be
// checked, the card stays with the reasons: silence would leave the reader unable to tell why the check is missing.
export function driftPanelMode(forecasts: { checkable: boolean }[]): "hidden" | "check" | "unchecked_only" {
  if (forecasts.length === 0) return "hidden";
  return forecasts.some((f) => f.checkable) ? "check" : "unchecked_only";
}

// The line for forecasts that cannot be checked. Each distinct reason is named with how many forecasts it applies to, so one
// reason is never given for forecasts that failed for another. No forecasts gives no line.
export function uncheckedReading(reasons: (string | null)[]): string | null {
  if (reasons.length === 0) return null;
  const counts = new Map<string, number>();
  for (const r of reasons) {
    const key = r ?? "no reason recorded";
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const n = reasons.length;
  const label = `${n} other stored forecast${n === 1 ? "" : "s"} cannot be checked`;
  if (counts.size === 1) return `${label}: ${[...counts.keys()][0]}.`;
  return `${label}: ${[...counts].map(([r, c]) => `${c} (${r})`).join("; ")}.`;
}
