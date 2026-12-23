import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { forecastCsv, forecastRows } from "../src/lib/forecastTable.ts";

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");

test("each forecast period is a row with its forecast and its low and high", () => {
  assert.deepEqual(forecastRows([10, 12], [8, 9], [12, 15], null), [
    { period: "Period 1", forecast: 10, low: 8, high: 12 },
    { period: "Period 2", forecast: 12, low: 9, high: 15 },
  ]);
});

test("a named period from the API is shown as the row label when it is present", () => {
  const rows = forecastRows([10, 12], [8, 9], [12, 15], ["December quarter 2026 (Oct to Dec)", null]);
  assert.equal(rows[0].period, "December quarter 2026 (Oct to Dec)");
  assert.equal(rows[1].period, "Period 2");
});

test("rows stop at the shortest of the three series", () => {
  assert.equal(forecastRows([1, 2, 3], [0, 1], [2, 3, 4], null).length, 2);
});

test("the CSV has the range's name in its headings, unformatted numbers, and quotes a label that needs it", () => {
  const csv = forecastCsv(forecastRows([1234.5, 2], [1000, 1], [1500, 3], ['Quarter, "Q4"']));
  const [header, first, second] = csv.trimEnd().split("\r\n");
  assert.equal(header, "Period,Forecast,Low (10th percentile),High (90th percentile)");
  assert.equal(first, '"Quarter, ""Q4""",1234.5,1000,1500');
  assert.equal(second, "Period 2,2,1,3");
});

// The band must reach 3 to 1 against the card it sits on, in both themes. The colours are read from the theme itself (index.css).
const css = read("src/index.css");
const [darkBlock, lightBlock] = [css.slice(0, css.indexOf('html[data-theme="light"]')), css.slice(css.indexOf('html[data-theme="light"]'))];
const token = (block: string, name: string) => {
  const m = new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})`).exec(block);
  assert.ok(m, `no ${name} in the theme`);
  return m[1];
};
const rgb = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
const lin = (c: number) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const lum = (c: number[]) => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
const ratio = (a: number[], b: number[]) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};
const over = (fg: number[], bg: number[], alpha: number) => fg.map((c, i) => alpha * c + (1 - alpha) * bg[i]);

test("the forecast band is at least 3 to 1 against its card in both themes", () => {
  const band = /bandFill = "fill-sand-1\/(\d+)"/.exec(read("src/components/Results.tsx"));
  assert.ok(band, "Results.tsx names the band fill");
  const alpha = Number(band[1]) / 100;
  for (const [name, block] of [["dark", darkBlock], ["light", lightBlock]] as const) {
    const card = rgb(token(block, "night-1"));
    const fill = over(rgb(token(block, "sand-1")), card, alpha);
    assert.ok(ratio(fill, card) >= 3, `${name} band is ${ratio(fill, card).toFixed(2)} to 1`);
  }
});

test("the forecast line keeps a dark halo under it, so it stays visible on the band", () => {
  const chart = read("src/components/Results.tsx");
  const halo = chart.indexOf('stroke="night-0"') >= 0 ? chart.indexOf('stroke="night-0"') : chart.indexOf("stroke-night-0");
  const line = chart.indexOf("stroke-ember");
  assert.ok(halo > 0 && line > halo, "a halo is drawn before the ember forecast line");
});
