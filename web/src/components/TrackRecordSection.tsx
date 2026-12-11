import { useEffect, useState } from "react";
import { api, type TrackBucket, type TrackRecord } from "../lib/api";

// Prophet's own record: every delivered forecast is written down when it is made and scored once its months are published.
// A step for a month already published when the forecast was made is not scored. Measured from files on this computer;
// loaded when the section opens.
const BUCKETS: [string, string][] = [
  ["0", "same month"],
  ["1-3", "1 to 3 months ahead"],
  ["4-12", "4 to 12 months ahead"],
  ["13+", "13 or more months ahead"],
];

const fmt = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 2 });

export function TrackRecordSection() {
  const [data, setData] = useState<TrackRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .trackRecord()
      .then(setData)
      .catch(() => setError("Couldn't load the track record. Try again."));
  }, []);
  if (error) return <p className="text-caption text-bad">{error}</p>;
  if (!data) return <p className="text-caption text-sand-1">Loading the track record…</p>;
  const targets = Object.keys(data.recorded).sort();
  if (targets.length === 0) return <p className="text-caption text-sand-1">No forecast has been recorded yet.</p>;
  const rows = targets.flatMap((t) =>
    BUCKETS.filter(([b]) => data.scores[t]?.[b] && typeof data.scores[t][b] === "object").map(([b, words]) => ({
      target: t,
      words,
      s: data.scores[t][b] as TrackBucket,
    })),
  );
  return (
    <div className="grid gap-4 text-caption text-sand-1">
      <p>
        {targets.map((t) => `${t} ${data.recorded[t]}`).join(", ")} forecasts recorded
        {data.recorded_since ? ` since ${data.recorded_since}` : ""}.{" "}
        {data.scored_at ? `Last scored ${data.scored_at.slice(0, 16).replace("T", " ")} UTC.` : "Not scored yet."}
      </p>
      {rows.length === 0 ? (
        <p>
          No forecast step has been published yet, so there is nothing to score.
          {Object.entries(data.observed_to).length > 0 &&
            ` Published to: ${Object.entries(data.observed_to)
              .map(([t, m]) => `${t} ${m}`)
              .join(", ")}.`}
        </p>
      ) : (
        <table className="w-full text-left tabular-nums">
          <caption className="sr-only">Scored forecast steps by target and months ahead</caption>
          <thead className="text-sand-0">
            <tr>
              <th scope="col" className="py-1 pr-3 font-semibold">Target</th>
              <th scope="col" className="py-1 pr-3 font-semibold">Horizon</th>
              <th scope="col" className="py-1 pr-3 font-semibold">Steps</th>
              <th scope="col" className="py-1 pr-3 font-semibold">Inside 10-90</th>
              <th scope="col" className="py-1 pr-3 font-semibold">Mean error</th>
              <th scope="col" className="py-1 font-semibold">Before scenarios</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.target}-${r.words}`} className="border-t border-sand-2/20">
                <td className="py-1 pr-3">{r.target}</td>
                <td className="py-1 pr-3">{r.words}</td>
                <td className="py-1 pr-3">{r.s.n}</td>
                <td className="py-1 pr-3">{Math.round(r.s.coverage * 100)}% (aim 80%)</td>
                <td className="py-1 pr-3">{fmt(r.s.mae)}</td>
                <td className="py-1">{r.s.base_mae === null ? "–" : fmt(r.s.base_mae)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {targets.some((t) => typeof data.scores[t]?.excluded_published === "number") && (
        <p>
          Not scored, because the month was already published when the forecast was made:{" "}
          {targets
            .filter((t) => typeof data.scores[t]?.excluded_published === "number")
            .map((t) => `${t} ${data.scores[t].excluded_published}`)
            .join(", ")}{" "}
          steps.
        </p>
      )}
    </div>
  );
}
