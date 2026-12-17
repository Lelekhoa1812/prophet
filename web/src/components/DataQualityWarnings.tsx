import { useEffect, useState } from "react";
import { api, type StoredForecast } from "../lib/api";
import { flaggedForecasts } from "../lib/dataQuality";
import { Card } from "./ui";

// Shows what was wrong with the history a stored forecast was made from, above the forecast checks. Shown only when some
// forecast has warnings. Logic: the forecast still ran; the warnings say what to check before reading its numbers.
export function DataQualityWarnings({ missionId, working }: { missionId: string; working: boolean }) {
  const [rows, setRows] = useState<StoredForecast[]>([]);

  useEffect(() => {
    if (working) return;
    let cancelled = false;
    api
      .forecasts(missionId)
      .then((r) => {
        if (!cancelled) setRows(r);
      })
      .catch(() => {
        if (!cancelled) setRows([]);
      });
    return () => {
      cancelled = true;
    };
  }, [missionId, working]);

  const flagged = flaggedForecasts(rows);
  if (flagged.length === 0) return null;
  return (
    <Card className="grid gap-3 p-4 sm:p-5">
      <section className="grid gap-2" aria-label="History warnings">
        <h3 className="text-caption font-bold text-sand-0">Check the history before reading these forecasts</h3>
        <p className="text-caption text-sand-1">The forecast still ran. These problems were in the history it was made from.</p>
        <ul className="grid gap-2 text-caption text-sand-1">
          {flagged.map((f) => (
            <li key={f.step} className="grid gap-0.5">
              <span className="text-sand-0">
                Step {f.step} · {f.horizon} steps ahead:
              </span>
              <ul className="list-disc pl-5">
                {f.data_quality.map((issue, i) => (
                  <li key={i}>{issue}</li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </section>
    </Card>
  );
}
