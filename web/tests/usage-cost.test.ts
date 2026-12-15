import { test } from "node:test";
import assert from "node:assert/strict";
import { costLine, formatMoney } from "../src/lib/usageCost.ts";

test("a fully priced answer shows one estimate, labelled as one", () => {
  const line = costLine({ estimate: true, by_currency: { AUD: 13.5 }, unpriced_models: [] });
  assert.ok(line);
  assert.match(line.text, /^≈ .*13\.50 est\.$/);
  assert.equal(line.title.includes("Every model in this answer has a price."), true);
});

test("an answer with an unpriced model says so and does not call the figure the whole bill", () => {
  const line = costLine({ estimate: true, by_currency: { USD: 1 }, unpriced_models: ["fr-auto"] });
  assert.ok(line);
  assert.match(line.text, /est\. \(some models unpriced\)$/);
  assert.match(line.title, /No price set for fr-auto/);
});

test("an answer whose models are all unpriced reads as not priced, never as free", () => {
  const line = costLine({ estimate: true, by_currency: {}, unpriced_models: ["fr-auto", "nim-big"] });
  assert.ok(line);
  assert.equal(line.text, "cost not priced");
  assert.match(line.title, /No price set for fr-auto, nim-big/);
});

test("a run that made no model call has no cost line at all", () => {
  assert.equal(costLine({ estimate: true, by_currency: {}, unpriced_models: [] }), null);
  assert.equal(costLine(undefined), null);
});

test("two currencies are shown as two figures and never added together", () => {
  const line = costLine({ estimate: true, by_currency: { AUD: 2, EUR: 4 }, unpriced_models: [] });
  assert.ok(line);
  assert.match(line.text, /^≈ .*2\.00 \+ .*4\.00 est\.$/);
});

test("very small amounts keep enough digits to be read", () => {
  assert.match(formatMoney(0.0123, "AUD"), /0\.0123/);
  assert.match(formatMoney(13.5, "AUD"), /13\.50/);
});
