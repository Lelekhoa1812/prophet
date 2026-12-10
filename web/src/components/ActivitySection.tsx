import { useEffect, useState } from "react";
import { api, type Overview } from "../lib/api";

// How Prophet has been used here over the last 30 days: runs by outcome and kind, run times, ratings, the commonest failure
// reasons and tokens per model. Everything is counted from this computer's database and usage ledger (measured, not
// estimated). Loaded when the section opens.
export function ActivitySection() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .overview(30)
      .then(setData)
      .catch(() => setError("Couldn't load the activity. Try again."));
  }, []);
  if (error) return <p className="text-caption text-bad">{error}</p>;
  if (!data) return <p className="text-caption text-sand-1">Loading activity…</p>;
  const share = data.answered_share === null ? "none ended yet" : `${Math.round(data.answered_share * 100)}%`;
  const rated = data.feedback.up + data.feedback.down;
  return (
    <div className="grid gap-5 text-caption text-sand-1">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Runs" value={String(data.runs)} note={`${data.kinds.full} full, ${data.kinds.quick} quick`} />
        <Stat label="Answered" value={share} note="of runs that ended" />
        <Stat label="Full run time" value={minutes(data.run_time.full.median_s)} note={spread(data.run_time.full, minutes)} />
        <Stat label="Quick answer time" value={seconds(data.run_time.quick.median_s)} note={spread(data.run_time.quick, seconds)} />
      </dl>
      <p>
        {rated === 0
          ? "No answers rated yet."
          : `Ratings: ${data.feedback.up} helpful, ${data.feedback.down} not helpful` +
            (data.feedback.down
              ? ` (${Object.entries(data.feedback.down_reasons)
                  .map(([r, n]) => `${r}: ${n}`)
                  .join(", ")})`
              : "") +
            "."}
        {data.feedback.flags
          ? ` ${data.feedback.flags === 1 ? "1 passage" : `${data.feedback.flags} passages`} flagged as wrong.`
          : ""}
      </p>
      {data.failures.length > 0 && (
        <div className="grid gap-1.5">
          <p className="font-semibold text-sand-0">Commonest reasons a run failed</p>
          <ul className="grid gap-1">
            {data.failures.map((f) => (
              <li key={f.reason} className="flex justify-between gap-3">
                <span className="min-w-0 [overflow-wrap:anywhere]">{f.reason}</span>
                <span className="shrink-0 tabular-nums">{f.runs}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {data.tokens.length > 0 && (
        <table className="w-full text-left">
          <caption className="mb-1.5 text-left font-semibold text-sand-0">Tokens by model (as each provider reported them)</caption>
          <thead>
            <tr className="text-sand-2">
              <th scope="col" className="py-1 font-normal">Model</th>
              <th scope="col" className="py-1 text-right font-normal">Calls</th>
              <th scope="col" className="py-1 text-right font-normal">Tokens</th>
            </tr>
          </thead>
          <tbody>
            {data.tokens.slice(0, 10).map((t) => (
              <tr key={`${t.provider}-${t.model}`} className="border-t border-sand-2/15">
                <td className="py-1 pr-2 [overflow-wrap:anywhere] text-sand-0">{t.model}</td>
                <td className="py-1 text-right tabular-nums">{t.calls.toLocaleString()}</td>
                <td className="py-1 text-right tabular-nums">{t.tokens.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function Stat({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="grid gap-0.5 rounded-lg bg-night-2 p-3">
      <dt className="text-micro text-sand-2">{label}</dt>
      <dd className="text-lg font-bold tabular-nums text-sand-0">{value}</dd>
      <dd className="text-micro text-sand-2">{note}</dd>
    </div>
  );
}

function spread(t: { runs: number; p90_s: number | null }, fmt: (s: number | null) => string): string {
  return t.p90_s === null ? `${t.runs} ended so far` : `median; 90% within ${fmt(t.p90_s)}`;
}

function minutes(s: number | null): string {
  if (s === null) return "not enough runs";
  return s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`;
}

function seconds(s: number | null): string {
  return s === null ? "not enough runs" : `${Math.round(s)} s`;
}
