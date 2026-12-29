// One series of a panel forecast, as the API gives it: the history it was fitted on, and the centre line and 10 to 90 band the
// pack drew. The results view draws the interactive chart for the series a person picks from the run card.
export type PanelSeries = { name: string; history: number[]; point: number[]; q10: number[]; q90: number[] };

// The chart's input for one series. A series with no forecast points has nothing to draw, so it gives null.
export function panelChartInput(s: PanelSeries): { history: number[]; fc: { config: null; point: number[]; q10: number[]; q50: null; q90: number[] } } | null {
  if (s.point.length < 1) return null;
  return { history: s.history, fc: { config: null, point: s.point, q10: s.q10, q50: null, q90: s.q90 } };
}
