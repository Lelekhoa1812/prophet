import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type DriftCheck, type StoredForecast, type TrackedForecast } from "../lib/api";
import { driftPanelMode, fmtPValue, horizonLabel, latestOnly, parseActuals, sourceLabel, trackedReading, uncheckedReading, verdictLabel } from "../lib/drift";
import { driftCountsLine } from "../lib/panelText";
import { Button, Card } from "./ui";

// Checks a stored forecast's 80 percent band against the actuals the reader types in. Nothing is saved: the result is only
// shown here. Logic: the list offers only forecasts whose band can be checked; a change of forecast clears the old result,
// so a verdict is never shown against the wrong forecast.
export function DriftAlert({ missionId, working, forecasts }: { missionId: string; working: boolean; forecasts: StoredForecast[] }) {
  const [tracked, setTracked] = useState<TrackedForecast[]>([]);
  const [step, setStep] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [result, setResult] = useState<DriftCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // A check still running when the forecast or the actuals change must not show its answer against the new choice.
  const latest = useRef(latestOnly());

  useEffect(() => {
    if (working) return;
    let cancelled = false;
    api
      .tracked(missionId)
      .then((r) => {
        if (!cancelled) setTracked(r);
      })
      .catch(() => {
        if (!cancelled) setTracked([]);
      });
    return () => {
      cancelled = true;
    };
  }, [missionId, working]);

  // Keeps the chosen forecast while it is still checkable; otherwise moves to the first checkable one.
  useEffect(() => {
    setStep((cur) => (cur !== null && forecasts.some((f) => f.checkable && f.step === cur) ? cur : (forecasts.find((f) => f.checkable)?.step ?? null)));
  }, [forecasts]);

  const mode = driftPanelMode(forecasts);
  if (mode === "hidden") return null;
  const checkable = forecasts.filter((f) => f.checkable);
  const notChecked = forecasts.filter((f) => !f.checkable);
  if (mode === "unchecked_only") {
    return (
      <Card className="grid gap-3 p-4 sm:p-5">
        <section className="grid gap-2" aria-label="Forecast drift check">
          <h3 className="text-caption font-bold text-sand-0">Does the band still hold?</h3>
          <p className="text-caption text-sand-1">{uncheckedReading(notChecked.map((f) => f.reason))}</p>
        </section>
      </Card>
    );
  }
  const chosen = checkable.find((f) => f.step === step) ?? checkable[0];

  function pick(next: number) {
    latest.current.start();
    setStep(next);
    setResult(null);
    setError(null);
  }

  async function check(e: FormEvent) {
    e.preventDefault();
    const parsed = parseActuals(text, chosen.horizon);
    if (!parsed.ok) {
      setError(parsed.error);
      setResult(null);
      return;
    }
    const id = latest.current.start();
    setBusy(true);
    setError(null);
    try {
      const r = await api.driftCheck(missionId, chosen.step, parsed.values);
      if (latest.current.current(id)) setResult(r);
    } catch (err) {
      if (latest.current.current(id)) {
        setResult(null);
        setError(err instanceof ApiError ? err.message : "The check could not be run. Try again.");
      }
    } finally {
      setBusy(false);     // cleared even for a stale check, so an edit made mid-check cannot leave the button disabled
    }
  }

  return (
    <Card className="grid gap-4 p-4 sm:p-5">
      <section className="grid gap-3" aria-label="Forecast drift check">
        <h3 className="text-caption font-bold text-sand-0">Does the band still hold?</h3>
        <p className="text-caption text-sand-1">
          Type the actuals that have happened since this forecast, one per line in step order. A blank line is a step not yet
          reached. The check is only shown here and is not saved.
        </p>
        {tracked.length > 0 && (
          <ul className="grid gap-2 text-caption text-sand-1" aria-label="Checked from the source run">
            {tracked.map((t) => (
              <li key={t.step} className="grid gap-0.5">
                <span className="text-sand-0">Step {t.step} ({sourceLabel(t.source)}): </span>
                {trackedReading(t)}
                {t.drift && (
                  <span className="block">
                    <span className="font-bold text-sand-0">{verdictLabel(t.drift.verdict)}.</span> {t.drift.reading}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="text-caption text-sand-2">Or type actuals by hand:</p>
        <form className="grid gap-3" onSubmit={check}>
          <label className="grid gap-1 text-caption text-sand-1">
            Forecast
            <select
              className="w-full min-w-0 rounded-md border border-sand-2/30 bg-transparent px-2 py-1 text-sand-0"
              value={chosen.step}
              onChange={(e) => pick(Number(e.target.value))}
            >
              {checkable.map((f) => (
                <option key={f.step} value={f.step}>
                  Step {f.step} · {horizonLabel(f.horizon)} · {sourceLabel(f.source)}
                </option>
              ))}
            </select>
          </label>
          {chosen.data_quality.length > 0 && (
            <div className="grid gap-1 text-caption text-sand-1">
              <p className="text-sand-0">Check the history for step {chosen.step} before reading this verdict:</p>
              <ul className="list-disc pl-5">
                {chosen.data_quality.map((issue, i) => (
                  <li key={i}>{issue}</li>
                ))}
              </ul>
            </div>
          )}
          <label className="grid gap-1 text-caption text-sand-1">
            Actuals, in step order
            <span id="drift-hint" className="text-caption text-sand-2">One value per line, or separated by commas. Write 4468, not 4,468: a comma always separates two steps.</span>
            <textarea
              className="min-h-24 rounded-md border border-sand-2/30 bg-transparent px-2 py-1 font-mono text-sand-0"
              value={text}
              onChange={(e) => {
                latest.current.start();
                setText(e.target.value);
                setResult(null);
                setError(null);
              }}
              placeholder={"12.4\n11.9\n-"}
              aria-describedby={error ? "drift-hint drift-error" : "drift-hint"}
            />
          </label>
          {error && (
            <p id="drift-error" role="alert" className="text-caption text-sand-0">
              {error}
            </p>
          )}
          <div>
            <Button type="submit" variant="secondary" disabled={busy}>
              {busy ? "Checking" : "Check the band"}
            </Button>
          </div>
        </form>
        {result && <DriftResult r={result} />}
        {notChecked.length > 0 && (
          <p className="text-caption text-sand-2">
            {uncheckedReading(notChecked.map((f) => f.reason))}
          </p>
        )}
      </section>
    </Card>
  );
}

function DriftResult({ r }: { r: DriftCheck }) {
  const outside = r.breaches;
  return (
    <div className="grid gap-1 border-t border-sand-2/15 pt-3" role="status">
      <p className="text-caption font-bold text-sand-0">{verdictLabel(r.verdict)}</p>
      <p className="text-caption text-sand-1">{r.reading}</p>
      <p className="text-caption tabular-nums text-sand-2">
        {driftCountsLine(r.matured, r.horizon)} · {outside} outside the band ({r.above} above, {r.below} below) · 20% is expected
        {r.p_value != null && ` · ${fmtPValue(r.p_value)}`}
      </p>
    </div>
  );
}
