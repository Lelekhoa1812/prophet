import { useEffect, useState } from "react";
import { api, type BacktestWindowBlock } from "../lib/api";
import { blocksFor, closerLabel, fmtMase, windowReading } from "../lib/backtestWindows";
import { stepCount } from "../lib/drift";
import { Card } from "./ui";

// Window by window: where each accuracy check's error came from. Shown once the work has stopped, like the panel table,
// so the table does not move under a reader.
export function BacktestWindows({ missionId, working }: { missionId: string; working: boolean }) {
  // Held with the mission they were read for, so a panel that moves to another mission shows nothing until its own blocks load.
  const [held, setHeld] = useState<{ missionId: string | null; blocks: BacktestWindowBlock[] }>({ missionId: null, blocks: [] });

  useEffect(() => {
    if (working) return;
    let cancelled = false;
    api
      .backtests(missionId)
      .then((r) => {
        if (!cancelled) setHeld({ missionId, blocks: r });
      })
      .catch(() => {
        if (!cancelled) setHeld({ missionId, blocks: [] });
      });
    return () => {
      cancelled = true;
    };
  }, [missionId, working]);

  const shown = blocksFor(held, missionId).filter((b) => b.windows.length > 0);
  if (shown.length === 0) return null;
  return (
    <Card className="grid gap-5 p-4 sm:p-5">
      {shown.map((b) => (
        <BlockBody key={`${b.step}-${b.series ?? ""}`} b={b} collapsible={shown.length > 1} />
      ))}
    </Card>
  );
}

// A panel can hold many series, so with more than one block each starts folded and the reader opens the one they want.
function BlockBody({ b, collapsible }: { b: BacktestWindowBlock; collapsible: boolean }) {
  const title = `Window by window${b.series ? `: ${b.series}` : ""}${b.horizon ? ` · ${stepCount(b.horizon)} ahead` : ""}`;
  const body = (
    <>
      {windowReading(b) && <p className="text-caption text-sand-1">{windowReading(b)}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-caption tabular-nums">
          <thead className="text-sand-2">
            <tr>
              <th scope="col" className="whitespace-nowrap py-1 pr-3 font-normal">Window ends</th>
              <th scope="col" className="whitespace-nowrap py-1 pr-3 font-normal">TimesFM MASE</th>
              <th scope="col" className="whitespace-nowrap py-1 pr-3 font-normal">Simple rule MASE</th>
              <th scope="col" className="whitespace-nowrap py-1 pr-3 font-normal">Closer</th>
              <th scope="col" className="whitespace-nowrap py-1 font-normal">Inside 80% range</th>
            </tr>
          </thead>
          <tbody>
            {b.windows.map((w) => (
              <tr key={w.origin} className="border-t border-sand-2/15 text-sand-1">
                <td className="whitespace-nowrap py-1 pr-3">{w.window_end_date ?? `point ${w.window_end}`}</td>
                <td className="whitespace-nowrap py-1 pr-3">{fmtMase(w.timesfm_mase)}</td>
                <td className="whitespace-nowrap py-1 pr-3">{fmtMase(w.best_baseline_mase)}</td>
                <td className="whitespace-nowrap py-1 pr-3">{closerLabel(w.timesfm_mase, w.best_baseline_mase, w.timesfm_wins)}</td>
                <td className="whitespace-nowrap py-1">{w.coverage_80 == null ? "–" : `${Math.round(w.coverage_80 * 100)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
  if (!collapsible) {
    return (
      <section className="grid gap-2" aria-label="Window by window">
        <h3 className="text-caption font-bold text-sand-0">{title}</h3>
        {body}
      </section>
    );
  }
  return (
    <details className="grid gap-2">
      <summary className="cursor-pointer text-caption font-bold text-sand-0">{title}</summary>
      <div className="grid gap-2">{body}</div>
    </details>
  );
}
