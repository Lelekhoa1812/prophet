// The forecast figures as rows, for the table beside each forecast chart and for copying as CSV. Numbers are passed in
// unformatted; the table formats them for the screen and the CSV keeps them exact.

// The name of the range the chart and the table show: the 10th and 90th percentile of the model's outcomes.
export const RANGE_NAME = "10th to 90th percentile, about 80%";

export type ForecastRow = { period: string; forecast: number; low: number; high: number };

// One row per forecast period. A period name from the API is used when it is there; otherwise the period is numbered.
export function forecastRows(point: number[], q10: number[], q90: number[], periods?: (string | null)[] | null): ForecastRow[] {
  const n = Math.min(point.length, q10.length, q90.length);
  return Array.from({ length: n }, (_, i) => ({
    period: periods?.[i]?.trim() || `Period ${i + 1}`,
    forecast: point[i],
    low: q10[i],
    high: q90[i],
  }));
}

// A CSV cell: quoted when it holds a comma, a quote or a line break, with quotes doubled.
function cell(v: string): string {
  return /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

export const CSV_HEADINGS = ["Period", "Forecast", "Low (10th percentile)", "High (90th percentile)"];

export function forecastCsv(rows: ForecastRow[]): string {
  const lines = rows.map((r) => [r.period, String(r.forecast), String(r.low), String(r.high)].map(cell).join(","));
  return [CSV_HEADINGS.map(cell).join(","), ...lines].join("\r\n") + "\r\n";
}
