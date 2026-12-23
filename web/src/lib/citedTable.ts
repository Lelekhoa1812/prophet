// Which rows of a cited table hold the figures the sentence quotes. The span names the table, not the cell, so the console looks for the
// sentence's own figures in it and marks what it finds; with no match it shows the first rows and says that it could not tell.
const FIGURE = /(?<![\w.])-?\d[\d,]*(?:\.\d+)?/g;

const value = (text: string): number => Number(text.replace(/,/g, ""));

// The figures in a sentence. A bare year names a period, and matching it would mark most rows of a dated table.
export function figuresIn(sentence: string): number[] {
  return (sentence.replace(/\u2212/g, "-").match(FIGURE) ?? [])
    .filter((f) => !/^(?:19|20)\d{2}$/.test(f))
    .map(value)
    .filter(Number.isFinite);
}

export function cellHolds(cell: string, figures: number[]): boolean {
  const t = cell.replace(/\u2212/g, "-").trim();
  if (!/^[^\d-]{0,3}-?\d[\d,]*(?:\.\d+)?\s*\D{0,3}$/.test(t)) return false;
  const v = figuresIn(t)[0];
  return v !== undefined && figures.some((f) => Math.abs(f) === Math.abs(v));
}

export type CitedRow = { index: number; cells: string[]; marked: boolean[] };

export function citedRows(rows: string[][], sentence: string, most = 12): { rows: CitedRow[]; found: boolean } {
  const figures = figuresIn(sentence);
  const all = rows.map((cells, index) => ({ index, cells, marked: cells.map((c) => cellHolds(c, figures)) }));
  const hits = all.filter((r) => r.marked.some(Boolean));
  return hits.length ? { rows: hits.slice(0, most), found: true } : { rows: all.slice(0, most), found: false };
}
