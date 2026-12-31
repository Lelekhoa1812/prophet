import { useId } from "react";
import {
  basisLine,
  confidenceLine,
  conflictLine,
  countsLine,
  directionSign,
  directionWord,
  evidenceHref,
  factorName,
  overlapLine,
  routeSteps,
  sizeLine,
  type ImpactFactor,
  type ImpactMapData,
} from "./ImpactMapModel";

// The impact map of a finished mission: each factor with its route to the target, direction, size (or why it is not sized),
// basis, confidence, what would change it and what it overlaps. Every factor is a native disclosure, so it opens and closes
// from the keyboard and the answer reads as a list at 375 px. Direction, size, basis and confidence are words, not colour.
export function ImpactMap({ impact }: { impact: ImpactMapData }) {
  const headingId = useId();
  if (impact.empty) {
    return (
      <section aria-labelledby={headingId} className="flex min-w-0 flex-col gap-2">
        <h3 id={headingId} className="text-sand-0">Impact map</h3>
        <p className="text-caption text-sand-1">{impact.notes[0] ?? "No driver map was recorded in this mission."}</p>
      </section>
    );
  }
  return (
    <section aria-labelledby={headingId} className="flex min-w-0 flex-col gap-3">
      <div className="flex min-w-0 flex-col gap-1">
        <h3 id={headingId} className="text-sand-0">Impact map</h3>
        <p className="text-caption text-sand-1 break-words">{countsLine(impact)}</p>
      </div>

      {impact.conflicts.length > 0 && (
        <section aria-labelledby={`${headingId}-conflicts`} className="flex min-w-0 flex-col gap-1 rounded border border-bad/60 p-3">
          <h4 id={`${headingId}-conflicts`} className="text-sand-0">Figures given different values</h4>
          <p className="text-caption text-sand-1">Settle which value is right, or say that they may differ.</p>
          <ul className="flex flex-col gap-2 pl-5 text-caption text-sand-0 list-disc">
            {impact.conflicts.map((c, i) => (
              <li key={`${c.measure}-${c.as_of}-${i}`} className="break-words">
                {conflictLine(c)}
              </li>
            ))}
          </ul>
        </section>
      )}

      <ol className="flex min-w-0 flex-col gap-2" aria-label="Factors">
        {impact.factors.map((f) => (
          <FactorItem key={f.family} factor={f} />
        ))}
      </ol>

      {impact.notes.length > 0 && (
        <section aria-label="Checks on the map" className="flex min-w-0 flex-col gap-1">
          <h4 className="text-sand-1">Checks on the map</h4>
          <ul className="flex flex-col gap-1 pl-5 text-caption text-sand-1 list-disc">
            {impact.notes.map((n, i) => (
              <li key={i} className="break-words">{n}</li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}

function FactorItem({ factor: f }: { factor: ImpactFactor }) {
  const href = evidenceHref(f.evidence);
  return (
    <li className="min-w-0 rounded border border-night-3 bg-night-2 p-3">
      <details className="min-w-0">
        <summary className="flex min-w-0 cursor-pointer flex-col gap-1 rounded focus-visible:outline-2 focus-visible:outline-ember">
          <span className="break-words text-sand-0">
            {factorName(f)}
            {f.older_record ? " (older record)" : ""}
            {f.in_conflict ? " (figure conflict)" : ""}
          </span>
          <span className="break-words text-caption text-sand-1">
            <span aria-hidden="true">{directionSign(f)} </span>
            {directionWord(f)}. {sizeLine(f.size)}.
          </span>
        </summary>
        <dl className="mt-3 grid min-w-0 grid-cols-1 gap-2 text-caption">
          <div className="min-w-0">
            <dt className="text-sand-2">Route to the target</dt>
            <dd className="min-w-0 text-sand-0">
              {routeSteps(f).length > 0 ? (
                <ol className="list-decimal pl-5">
                  {routeSteps(f).map((s, i) => (
                    <li key={i} className="break-words">{s}</li>
                  ))}
                </ol>
              ) : (
                "Not recorded"
              )}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="text-sand-2">Size</dt>
            <dd className="break-words text-sand-0">{sizeLine(f.size)}</dd>
          </div>
          <div className="min-w-0">
            <dt className="text-sand-2">Basis</dt>
            <dd className="break-words text-sand-0">{basisLine(f)}</dd>
          </div>
          <div className="min-w-0">
            <dt className="text-sand-2">Confidence</dt>
            <dd className="break-words text-sand-0">{confidenceLine(f)}</dd>
          </div>
          <div className="min-w-0">
            <dt className="text-sand-2">Source</dt>
            <dd className="break-words text-sand-0">
              {href ? (
                <a href={href} target="_blank" rel="noreferrer" className="break-all text-ember underline">
                  {f.evidence}
                </a>
              ) : (
                f.evidence || "Not recorded"
              )}
              {f.traced ? "" : " (not found in a call of this mission)"}
              {f.unfound?.length ? ` (not found in this source: ${f.unfound.join(", ")})` : ""}
            </dd>
          </div>
          {f.would_change && (
            <div className="min-w-0">
              <dt className="text-sand-2">What would change it</dt>
              <dd className="break-words text-sand-0">{f.would_change}</dd>
            </div>
          )}
          {f.counter && (
            <div className="min-w-0">
              <dt className="text-sand-2">Evidence against it</dt>
              <dd className="break-words text-sand-0">{f.counter}</dd>
            </div>
          )}
          <div className="min-w-0">
            <dt className="text-sand-2">Overlaps with</dt>
            <dd className="break-words text-sand-0">{overlapLine(f.overlaps)}</dd>
          </div>
        </dl>
      </details>
    </li>
  );
}
