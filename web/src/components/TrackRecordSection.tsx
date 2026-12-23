import { useEffect, useState } from "react";
import { BUCKET_WORDS, fetchScorecard, skillWords, verdictWords, type Scorecard } from "../lib/scorecard";

// Prophet's own record, as a scorecard: every delivered forecast step is scored once its month is published, against a plain
// "no change from the last observed value" guess. Measured from files on this computer; loaded when the section opens.
// A step for a month already published when the forecast was made is not scored. Too few distinct target-months is said.

const fmt = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 2 });
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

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
  const targets = Object.keys(data.targets).sort();
  const recorded = Object.keys(data.recorded).sort();
  if (recorded.length === 0) return <p className="text-caption text-sand-1">No forecast has been recorded yet.</p>;
  const rows = targets.flatMap((t) =>
    BUCKET_WORDS.filter(([b]) => data.targets[t].buckets[b]).map(([b, words]) => ({ target: t, words, s: data.targets[t].buckets[b] })),
  );
  const refreshed = data.refresh.last_success_at
    ? `Refreshed ${new Date(data.refresh.last_success_at * 1000).toISOString().slice(0, 16).replace("T", " ")} UTC.`
    : "Not refreshed yet.";
  const pending = targets.reduce((n, t) => n + data.targets[t].steps_pending, 0);
  const excluded = targets.reduce((n, t) => n + data.targets[t].excluded_published, 0);
  return (
    <div className="grid gap-4 text-caption text-sand-1">
      <p>
        {recorded.map((t) => `${t} ${data.recorded[t]}`).join(", ")} {plural(recorded.length, "target", "targets")} recorded.{" "}
        {data.scored_at ? `Last scored ${data.scored_at.slice(0, 16).replace("T", " ")} UTC.` : "Not scored yet."} {refreshed}
      </p>
      <p>
        Each row counts forecast steps, and the distinct target-months behind them: steps for the same month are not independent.
        Below {data.min_target_months} distinct target-months a row is too few to judge.
      </p>
      {rows.length === 0 ? (
        <p>
          No forecast step has been published yet, so there is nothing to score. {pending} steps are waiting for their month.
          {Object.keys(data.observed_to).length > 0 &&
            ` Published to: ${Object.entries(data.observed_to)
              .map(([t, m]) => `${t} ${m}`)
              .join(", ")}.`}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left tabular-nums">
            <caption className="sr-only">Scored forecast steps by target and months ahead</caption>
            <thead className="text-sand-0">
              <tr>
                <th scope="col" className="py-1 pr-3 font-semibold">Target</th>
                <th scope="col" className="py-1 pr-3 font-semibold">Horizon</th>
                <th scope="col" className="py-1 pr-3 font-semibold">Forecasts</th>
                <th scope="col" className="py-1 pr-3 font-semibold">Steps</th>
                <th scope="col" className="py-1 pr-3 font-semibold">Target-months</th>
                <th scope="col" className="py-1 pr-3 font-semibold">Inside 10-90</th>
                <th scope="col" className="py-1 pr-3 font-semibold">Mean error</th>
                <th scope="col" className="py-1 pr-3 font-semibold">No-change error</th>
                <th scope="col" className="py-1 font-semibold">Skill</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={`${r.target}-${r.words}`} className="border-t border-sand-2/20">
                  <td className="py-1 pr-3">{data.names[r.target] ?? r.target}</td>
                  <td className="py-1 pr-3">{r.words}</td>
                  <td className="py-1 pr-3">{r.s.forecasts}</td>
                  <td className="py-1 pr-3">{r.s.steps}</td>
                  <td className="py-1 pr-3">
                    {r.s.target_months}
                    {r.s.verdict !== "scored" && <span className="block text-sand-2">{verdictWords(r.s.verdict)}</span>}
                  </td>
                  <td className="py-1 pr-3">{Math.round(r.s.coverage * 100)}% (aim 80%)</td>
                  <td className="py-1 pr-3">{fmt(r.s.mae)}</td>
                  <td className="py-1 pr-3">{r.s.no_change_mae === null ? "–" : fmt(r.s.no_change_mae)}</td>
                  <td className="py-1" title={skillWords(r.s.skill)}>
                    {r.s.skill === null ? "–" : `${r.s.skill >= 0 ? "+" : ""}${fmt(r.s.skill)}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pending > 0 && rows.length > 0 && <p>{plural(pending, "step is", "steps are")} waiting for the month to be published.</p>}
      {excluded > 0 && (
        <p>
          Not scored, because the month was already published when the forecast was made: {excluded} steps.
        </p>
      )}
      {Object.keys(data.not_scorable).length > 0 && (
        <div>
          <p>Not scored, because the scorer cannot read the source yet:</p>
          <ul className="list-disc pl-5">
            {Object.entries(data.not_scorable).map(([t, v]) => (
              <li key={t}>
                {data.names[t] ?? t}: {plural(v.recorded, "forecast", "forecasts")}. {v.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
      {data.revisions.length > 0 && (
        <p>
          {plural(data.revisions.length, "published figure has", "published figures have")} been revised since first published. The
          first published value is the one scored.
        </p>
      )}
      {data.refresh.failures ? <p className="text-bad">The last refresh failed: {data.refresh.last_error}</p> : null}
    </div>
  );
}
