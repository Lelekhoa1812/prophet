import { useEffect, useState } from "react";
import { BUCKETS, aheadWords, fetchScorecard, matchLine, skillWords, type Scorecard } from "../lib/scorecard";

// Prophet's own record: every delivered forecast is scored once the real figure is published, against a plain "no change from
// the last known figure" guess. Measured from files on this computer; loaded when the section opens. Forecasts of the same
// month are not independent, so the number of different periods stands beside the number of forecasts.

const fmt = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 2 });
const plural = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const TH = "py-1 pr-3 font-semibold";
const TD = "py-1 pr-3 align-top";

export function TrackRecordSection() {
  const [data, setData] = useState<Scorecard | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    fetchScorecard()
      .then(setData)
      .catch(() => setError("Couldn't load the track record. Try again."));
  }, []);
  if (error) return <p className="text-caption text-bad">{error}</p>;
  if (!data) return <p className="text-caption text-sand-1">Loading the track record…</p>;
  const name = (t: string) => data.names[t] ?? t;
  const total = Object.values(data.recorded).reduce((n, v) => n + v, 0);
  const matches = Object.entries(data.outcomes ?? {});
  const matchList = matches.length > 0 && (
    <ul className="list-disc pl-5">
      {matches.map(([league, m]) => (
        <li key={league}>{matchLine(league, m)}</li>
      ))}
    </ul>
  );
  if (total === 0 && matches.length > 0) return <div className="text-caption text-sand-1">{matchList}</div>;
  if (total === 0) return <p className="text-caption text-sand-1">No forecast has been recorded yet.</p>;
  const targets = Object.keys(data.targets).sort((a, b) => name(a).localeCompare(name(b)));
  const rows = targets.flatMap((t) =>
    BUCKETS.filter((b) => data.targets[t].buckets[b]).map((b) => ({ target: t, ahead: aheadWords(b, data.targets[t].frequency), s: data.targets[t].buckets[b] })),
  );
  const pending = targets.reduce((n, t) => n + data.targets[t].steps_pending, 0);
  const excluded = targets.reduce((n, t) => n + data.targets[t].excluded_published, 0);
  const unread = Object.entries(data.not_scorable);
  return (
    <div className="grid gap-3 text-caption text-sand-1">
      <p>
        {plural(total, "forecast", "forecasts")} recorded.{" "}
        {data.scored_at ? `Last scored ${new Date(data.scored_at).toLocaleString()}.` : "Not scored yet. Prophet checks for published figures once a day."}
      </p>
      {rows.length > 0 && (
        <>
          <p>
            A row with fewer than {data.min_target_months} different periods is too few to judge. The range should hold the real figure about 80%
            of the time.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left tabular-nums">
              <caption className="sr-only">Forecasts scored against published figures, by how far ahead they looked</caption>
              <thead className="text-sand-0">
                <tr>
                  <th scope="col" className={TH}>Forecast</th>
                  <th scope="col" className={TH}>Forecasts scored</th>
                  <th scope="col" className={TH}>Different periods</th>
                  <th scope="col" className={TH}>Inside the range</th>
                  <th scope="col" className={TH}>Average miss</th>
                  <th scope="col" className={TH}>Miss if nothing changed</th>
                  <th scope="col" className={TH}>Against no change</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.target}-${r.ahead}`} className="border-t border-sand-2/20">
                    <th scope="row" className={`${TD} font-normal text-sand-0`}>
                      {name(r.target)}
                      <span className="block text-sand-2">{r.ahead}</span>
                    </th>
                    <td className={TD}>{r.s.forecasts}</td>
                    <td className={TD}>{r.s.target_months}</td>
                    <td className={TD}>{Math.round(r.s.coverage * 100)}%</td>
                    <td className={TD}>{fmt(r.s.mae)}</td>
                    <td className={TD}>{r.s.no_change_mae === null ? "–" : fmt(r.s.no_change_mae)}</td>
                    <td className={TD}>{skillWords(r.s.skill, r.s.verdict)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {matchList}
      {data.scored_at && pending > 0 && <p>{plural(pending, "forecast figure is", "forecast figures are")} waiting for the real one to be published.</p>}
      {excluded > 0 && (
        <p>{plural(excluded, "figure was", "figures were")} already published when the forecast was made, so {excluded === 1 ? "it is" : "they are"} not scored.</p>
      )}
      {unread.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sand-0">Not scored: {plural(unread.reduce((n, [, v]) => n + v.recorded, 0), "forecast", "forecasts")}</summary>
          <ul className="list-disc pl-5 pt-1">
            {unread.map(([t, v]) => (
              <li key={t}>
                {name(t)} ({v.recorded.toLocaleString()}): {v.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
      {data.revisions.length > 0 && (
        <p>
          {plural(data.revisions.length, "published figure has", "published figures have")} been revised since. The first published value is the one
          scored.
        </p>
      )}
      {data.refresh.failures ? <p className="text-bad">The last check for published figures failed: {data.refresh.last_error}</p> : null}
    </div>
  );
}
