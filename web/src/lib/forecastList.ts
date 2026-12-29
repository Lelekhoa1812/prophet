// What the sidebar says in place of the forecast list when it has no rows: still loading, failed to load, or really nothing yet.
export type ForecastListStatus = "loading" | "ready" | "failed";

export function emptyForecastList(status: ForecastListStatus): string {
  if (status === "loading") return "Loading your forecasts…";
  if (status === "failed") return "Couldn't load your forecasts. Refresh the page to try again.";
  return "Nothing yet.";
}
