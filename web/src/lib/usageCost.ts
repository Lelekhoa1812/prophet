// The cost of one answer, shown as an estimate from the owner's own prices (per million tokens). A model with no price is
// named, not counted as free, so the figure is a floor and the words say so.

export type RunCost = {
  estimate: true;
  by_currency: Record<string, number>;
  unpriced_models: string[];
};

export function formatMoney(amount: number, currency: string): string {
  return new Intl.NumberFormat("en-AU", {
    style: "currency",
    currency,
    maximumFractionDigits: amount > 0 && amount < 1 ? 4 : 2,
  }).format(amount);
}

// The footer text for a run's cost, or null when the run made no model call (nothing to price). Priced amounts are summed
// per currency and never mixed: two currencies read as two figures joined by a plus sign.
export function costLine(cost: RunCost | undefined): { text: string; title: string } | null {
  if (!cost) return null;
  const priced = Object.entries(cost.by_currency);
  const unpriced = cost.unpriced_models;
  if (priced.length === 0 && unpriced.length === 0) return null;
  const named = unpriced.length
    ? `No price set for ${unpriced.join(", ")}. Set one in the usage panel to include ${unpriced.length === 1 ? "it" : "them"}.`
    : "Every model in this answer has a price.";
  if (priced.length === 0) {
    return { text: "cost not priced", title: named };
  }
  const amounts = priced.map(([currency, amount]) => formatMoney(amount, currency)).join(" + ");
  return {
    text: `≈ ${amounts} est.${unpriced.length ? " (some models unpriced)" : ""}`,
    title: `An estimate from your prices, per million tokens. ${named}`,
  };
}
