import { useEffect, useState } from "react";
import { api, type UsagePrices } from "../lib/api";
import { errorMessage } from "../lib/format";
import { formatMoney } from "../lib/usageCost";
import { Button } from "./ui";

// The owner's price for one model, per million tokens. It is an estimate for the answer footer, and it is the owner's own
// figure: Prophet never looks prices up. Saving with both prices empty clears the model's price.
export function PriceRow({ modelId, modelLabel }: { modelId: string; modelLabel: string | null }) {
  const [view, setView] = useState<UsagePrices | null>(null);
  const [currency, setCurrency] = useState("AUD");
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .usagePrices()
      .then((v) => {
        if (!live) return;
        setView(v);
        const mine = v.prices[modelId];
        setCurrency(mine?.currency ?? "AUD");
        setInput(mine ? String(mine.input_per_million) : "");
        setOutput(mine ? String(mine.output_per_million) : "");
      })
      .catch((err) => live && setNote(errorMessage(err, "Couldn't read the prices. Try again.")));
    return () => {
      live = false;
    };
  }, [modelId]);

  const mine = view?.prices[modelId] ?? null;
  const save = async (clear: boolean) => {
    const i = Number(input);
    const o = Number(output);
    if (!clear && (input.trim() === "" || output.trim() === "" || !Number.isFinite(i) || !Number.isFinite(o))) {
      setNote("Enter both prices as numbers, or clear the price.");
      return;
    }
    setBusy(true);
    setNote("");
    try {
      const next = await api.setUsagePrice({
        model: modelId,
        currency,
        input_per_million: clear ? null : i,
        output_per_million: clear ? null : o,
      });
      setView(next);
      setNote(clear ? "Price cleared." : "Price saved.");
      if (clear) {
        setInput("");
        setOutput("");
      }
    } catch (err) {
      setNote(errorMessage(err, "Couldn't save the price. Try again."));
    } finally {
      setBusy(false);
    }
  };

  const fieldClass =
    "h-11 min-w-0 rounded-lg border border-sand-2/40 bg-night-2 px-3 text-base tabular-nums text-sand-0 placeholder:text-sand-2 focus:border-ember focus:outline-none";
  return (
    <section aria-label={`Price for ${modelLabel ?? "this model"}`} className="grid gap-2 border-t border-sand-2/20 pt-3">
      <h3 className="text-caption text-sand-1">Price for {modelLabel ?? "this model"}</h3>
      <p className="text-micro text-sand-2">
        {mine
          ? `${formatMoney(mine.input_per_million, mine.currency)} in, ${formatMoney(mine.output_per_million, mine.currency)} out, per million tokens. Answers show an estimate.`
          : "No price set, so answers from this model show as not priced."}
      </p>
      <div className="grid grid-cols-[auto_1fr_1fr] items-end gap-2">
        <label className="grid gap-1 text-micro text-sand-2">
          Currency
          <select value={currency} onChange={(e) => setCurrency(e.target.value)} className={fieldClass} disabled={busy}>
            {(view?.currencies ?? ["AUD"]).map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-micro text-sand-2">
          Input per million
          <input type="number" min="0" step="any" inputMode="decimal" value={input} onChange={(e) => setInput(e.target.value)} className={fieldClass} disabled={busy} />
        </label>
        <label className="grid gap-1 text-micro text-sand-2">
          Output per million
          <input type="number" min="0" step="any" inputMode="decimal" value={output} onChange={(e) => setOutput(e.target.value)} className={fieldClass} disabled={busy} />
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="secondary" size="sm" onClick={() => void save(false)} disabled={busy}>
          Save price
        </Button>
        {mine && (
          <Button variant="ghost" size="sm" onClick={() => void save(true)} disabled={busy}>
            Clear price
          </Button>
        )}
        <span role="status" className="text-micro text-sand-2">{note}</span>
      </div>
    </section>
  );
}
