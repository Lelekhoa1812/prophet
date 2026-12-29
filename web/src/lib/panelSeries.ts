// One series of a panel forecast, as the API gives it: the history it was fitted on, and the centre line and 10 to 90 band the
// pack drew. The results view draws the interactive chart for the series a person picks from the run card. provenance_label is
// the source the pack recorded for the run; absent or null means none was recorded, and the chart says so.
export type PanelSeries = { name: string; history: number[]; point: number[]; q10: number[]; q90: number[]; provenance_label?: string | null; config?: Record<string, unknown> | null };

// Shown in place of a chart when a series has no forecast points.
export const NO_FORECAST_TEXT = "No forecast for this series.";

// A series whose run recorded no band is told so: the chart says the band source was not recorded, rather than calling it a
// raw TimesFM band, which would be a claim the run never made.
const BAND_NOT_RECORDED = { band_source: "not_recorded" };

// The chart's input for one series. A series with no forecast points has nothing to draw, so it gives null.
export function panelChartInput(s: PanelSeries): {
  history: number[];
  fc: { config: Record<string, unknown>; point: number[]; q10: number[]; q50: null; q90: number[]; provenance_label: string | null };
} | null {
  if (s.point.length < 1) return null;
  return {
    history: s.history,
    fc: { config: s.config ?? BAND_NOT_RECORDED, point: s.point, q10: s.q10, q50: null, q90: s.q90, provenance_label: s.provenance_label ?? null },
  };
}
