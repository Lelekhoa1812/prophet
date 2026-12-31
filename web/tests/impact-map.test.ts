import assert from "node:assert/strict";
import { test } from "node:test";
import {
  basisLine,
  confidenceLine,
  countsLine,
  directionSign,
  directionWord,
  evidenceHref,
  overlapLine,
  routeSteps,
  sizeLine,
  unfoundLine,
  type ImpactFactor,
  type ImpactMapData,
} from "../src/components/ImpactMapModel.ts";

const base: ImpactFactor = {
  family: "cash_rate_pass_through",
  kind: "economic",
  signal: "RBA cut passes to variable rates",
  direction: "up",
  direction_word: "Up",
  route: ["RBA cut", "mortgage rates fall", "rents rise"],
  size: { sized: true, text: "0.5 to 1 %, 12 months", low: 0.5, high: 1, unit: "%", horizon: "12 months" },
  basis: "judgement",
  basis_recorded: "judgement",
  basis_note: "",
  evidence: "https://www.rba.gov.au/statistics/tables/csv/f1.1-data.csv",
  evidence_kind: "researched",
  traced: true,
  confidence: "low",
  confidence_reason: "thin data",
  would_change: "vacancy keeps rising",
  counter: "",
  overlaps: [],
  measure: "",
  in_conflict: false,
  older_record: false,
};

// Direction is always a word, so colour is never the only cue.
test("direction is a word, with a symbol that screen readers skip", () => {
  assert.equal(directionWord(base), "Up");
  assert.equal(directionWord({ ...base, direction: "none", direction_word: "" }), "Unclear");
  assert.equal(directionSign({ direction: "down" }), "▼");
  assert.equal(directionSign({ direction: "mixed" }), "◆");
});

test("size says the figure with its unit and horizon, or why it is not sized", () => {
  assert.equal(sizeLine(base.size), "0.5 to 1 %, 12 months");
  assert.equal(sizeLine({ sized: false, reason: "no source gives an elasticity" }), "Not sized: no source gives an elasticity");
  assert.equal(sizeLine({ sized: false, reason: "" }), "Not sized: no reason given");
  assert.equal(sizeLine(undefined), "Not sized: no size recorded");
});

test("an older record shows that its size was not recorded", () => {
  assert.equal(sizeLine({ sized: false, reason: "not recorded (an older record)" }), "Not sized: not recorded (an older record)");
});

test("basis says what holds the size, and that a downgraded one is judgement with its reason", () => {
  assert.equal(basisLine({ ...base, basis: "measured", basis_note: "" }), "Measured in this mission");
  assert.equal(basisLine({ ...base, basis: "published" }), "Published estimate");
  assert.equal(
    basisLine({ ...base, basis: "judgement", basis_note: "no test call of this mission prints its evidence" }),
    "Prophet's judgement (no test call of this mission prints its evidence)",
  );
  assert.equal(basisLine({ ...base, size: { sized: false, reason: "x" }, basis: null }), "No size, so no basis");
});

test("confidence is stated in words, with its reason, or as not stated", () => {
  assert.equal(confidenceLine(base), "Confidence: low, thin data");
  assert.equal(confidenceLine({ confidence: null, confidence_reason: "" }), "Confidence: not stated");
});

test("an overlap that names no factor is flagged, and none declared is said", () => {
  assert.equal(overlapLine([]), "None declared");
  assert.equal(overlapLine([{ family: "mortgage_rates", known: true }]), "mortgage rates");
  assert.equal(overlapLine([{ family: "ghost", known: false }]), "ghost (names no factor)");
});

test("the route is listed in order and blank steps are dropped", () => {
  assert.deepEqual(routeSteps({ route: ["a", " ", "b"] }), ["a", "b"]);
  assert.deepEqual(routeSteps({ route: [] }), []);
});

test("only an http or https source becomes a link", () => {
  assert.equal(evidenceHref("https://example.test/x"), "https://example.test/x");
  assert.equal(evidenceHref("run id 3f9a"), null);
  assert.equal(evidenceHref("javascript:alert(1)"), null);
});

test("the map's counts read as one line, with the older records named", () => {
  const impact: ImpactMapData = {
    empty: false,
    factors: [base],
    conflicts: [],
    notes: [],
    lead_note: null,
    counts: { factors: 2, sized: 1, measured: 0, published: 0, judgement: 1, older_records: 1, untraced: 0, figures: 3, conflicts: 1 },
  };
  assert.equal(countsLine(impact), "2 factors, 1 sized, 1 figure conflict, 1 older record without routes or sizes");
});

test("figures the cited source does not print are named apart from figures the run never printed", () => {
  assert.equal(unfoundLine({}), "");
  assert.equal(unfoundLine({ unfound: ["4.33%"] }), "not in the cited source: 4.33%");
  assert.equal(
    unfoundLine({ unfound: ["4.33%", "6.71%"], not_in_run: ["6.71%"] }),
    "not in the cited source: 4.33%; not found in this run: 6.71%",
  );
});
