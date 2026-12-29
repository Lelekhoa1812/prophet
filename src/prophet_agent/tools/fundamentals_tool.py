"""driver_map and scenario_forecast: what moves the outcome, recorded with its evidence, and scenarios mixed into a forecast.

Motivation vs Logic
Motivation (owner review, 2026-11-27): "the predictions on most missions haven't accounted for other fundamental factors,
such as political and geopolitical, economic and other factors that could drive the final decision". The planner searched
for the series and, at most, one covariate; nothing made it map the drivers, measure them, compare with official and market
forecasts, or carry an event risk into the delivered range.
Logic:
- ``driver_map`` action ``plan`` returns the driver families for the target's domain (research.driver_families): what each
  family is, the data that measures it and search queries, and the benchmarks to compare with. They are suggestions.
  Action ``record`` takes the findings (family, signal, kind researched / tested / benchmark, direction, effect, evidence),
  the benchmarks (source, value, evidence) and the scenarios (name, probability, impact), and writes driver_map.csv, .json,
  .png and .svg. Evidence is a URL, a dataset or file name, or a run id that a call in this mission used or returned; the
  driver table (runtime.driver_quality) traces each one to that call and drops what it cannot trace. A finding may name any
  factor: which factors matter is the model's decision (owner, 2026-12-22), so no name is preferred and nothing is counted.
- ``scenario_forecast`` takes the run id of a forecast_report pack and up to six scenarios (probability, shift in units or
  per cent, start, ramp, end), mixes them into the pack's distribution (forecast.scenarios) and writes the scenario chart,
  table and JSON. The mixed quantiles are the delivered range when this is the newest prediction.
"""
from __future__ import annotations

import json
import re
from typing import Any

from prophet_agent.forecast.scenarios import _plain_number
from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime import impact_map as im
from prophet_agent.runtime.runner import Tool
from prophet_agent.sandbox.runner import SANDBOX_ROOT

KINDS = ("researched", "tested", "benchmark")
DIRECTIONS = ("up", "down", "mixed", "none")
# Round 20261207-172038 (GOLD 1b61997d, SPX 8b981423): the lead sent "positive", "negative", "neutral" and "uncertain" for the push
# on the target, and three record calls for the industrial findings were refused on the word, so the dimension stayed uncovered.
# These read as the same push; a leading direction word ("down, rates fall ...") is read by its first word.
DIRECTION_SYNONYMS = {"positive": "up", "higher": "up", "rising": "up", "negative": "down", "lower": "down", "falling": "down",
                      "neutral": "none", "flat": "none", "uncertain": "mixed", "unclear": "mixed"}
MAX_FINDINGS = 60
OPTIONAL_FIELDS = ("lens", "magnitude", "magnitude_kind", "lag", "counter", "trigger")
RUN_ID = re.compile(r"^[0-9a-f]{32}$")


def _text(v: Any, n: int) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:n]


KIND_SYNONYMS = {"model": "researched", "modelled": "researched", "modeled": "researched", "source": "researched",
                 "read": "researched", "data": "researched", "found": "researched", "observed": "researched",
                 "estimate": "researched", "signal": "researched", "research": "researched", "news": "researched",
                 "measured": "tested", "test": "tested", "backtest": "tested", "backtested": "tested", "scored": "tested",
                 "regression": "tested", "market": "benchmark", "official": "benchmark", "outlook": "benchmark",
                 "forecast": "benchmark", "consensus": "benchmark",
                 "judgement": "researched", "judgment": "researched"}


def _direction(raw: Any) -> str | None:
    """The push on the target as one of DIRECTIONS: the word itself, a synonym, or the leading word of a longer note."""
    text = _text(raw, 60).lower().strip()
    if not text:
        return "none"
    if text in DIRECTIONS:
        return text
    if text in DIRECTION_SYNONYMS:
        return DIRECTION_SYNONYMS[text]
    lead = re.match(r"[a-z]+", text)
    if lead:
        word = lead.group(0)
        if word in DIRECTIONS:
            return word
        return DIRECTION_SYNONYMS.get(word)
    return None


def _keep_valid(items: list, parse, label: str, rejected: list | None) -> list[dict]:
    """Each item parsed on its own. Round 20261209-072935 (GOLD 8df665f9): the lead's last record call carried the central bank
    buying and mine supply findings (the industrial dimension) with three benchmarks whose figure sat under "target", and the
    whole call was refused on benchmark 1; the mission ended partial with the industrial dimension uncovered although its
    research was done. One bad item no longer discards the good ones: the bad ones are named in the result with their reason,
    and the call is refused only when none of its items is valid (so the lead still learns the rule)."""
    out, errors = [], []
    for i, item in enumerate(items, start=1):
        try:
            out.append(parse(i, item))
        except ValueError as exc:
            errors.append(str(exc))
    if errors and (rejected is None or not out):
        raise ValueError(errors[0])
    if rejected is not None:
        rejected.extend(f"{label}: {e}" for e in errors)
    return out


def _findings(raw: Any, rejected: list | None = None) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_FINDINGS:
        raise ValueError(f"findings must be a list of at most {MAX_FINDINGS} objects")
    return _keep_valid(raw, _finding, "finding", rejected)


def _finding(i: int, f: Any) -> dict:
    if not isinstance(f, dict):
        raise ValueError(f"finding {i} must be an object {{family, signal, kind, direction, effect, evidence}}")
    written = re.sub(r"^other:\s*", "", _text(f.get("family"), 60), flags=re.I)
    fam = re.sub(r"[\s-]+", "_", written.lower())
    if not fam:
        raise ValueError(f"finding {i}: family must name the factor in a few words (for example 'childcare cost')")
    kind = _text(f.get("kind"), 80).lower()
    # Round 20261201-221845 (SPX): two record calls failed whole on one finding with kind "model" (a model's probability, read
    # from a call), and the mission ended partial with "no driver map". A word that names one of the three kinds is read as
    # it; whether a "tested" finding counts is still decided by its evidence (a call that measured it), not its word.
    # AURATE 251c7e4e copied the help text: "researched (read in a source)".
    # China steel c781690c wrote kind "judgement" for who gains and loses; labelled judgement stays researched, not a test.
    kind = KIND_SYNONYMS.get(kind, kind)
    if kind not in KINDS:
        lead = re.match(r"[a-z]+", kind)
        if lead:
            word = lead.group(0)
            kind = KIND_SYNONYMS.get(word, word)
    if kind not in KINDS:
        raise ValueError(f"finding {i}: kind must be one of {list(KINDS)}: researched (read in a source), tested "
                         "(measured against the target: a covariate backtest, a lead-lag or regression test), or "
                         "benchmark (an official or market forecast of the target)")
    direction = _direction(f.get("direction"))
    if direction is None:
        raise ValueError(f"finding {i}: direction must be one of {list(DIRECTIONS)} (its push on the target); "
                         "positive reads as up, negative as down, neutral as none, uncertain as mixed")
    evidence = _text(f.get("evidence"), 300)
    if len(evidence) < 6:
        raise ValueError(f"finding {i}: evidence must name where it came from: the URL, dataset or file name, or the "
                         "run id of the call that found or tested it")
    signal = _text(f.get("signal"), 120)
    if not signal:
        raise ValueError(f"finding {i}: signal must say what was found (for example 'trimmed mean CPI 3.1% y/y, Q3')")
    rec = {"family": fam, "signal": signal, "kind": kind, "direction": direction,
           "effect": _text(f.get("effect"), 300), "evidence": evidence}
    if written != written.lower():
        rec["name"] = written.replace("_", " ")     # shown to the reader as written ("RBA monetary policy"); the key is the slug
    # Mission 19: the validity fields of a driver (size, timing, the evidence against it, what would change the view) are
    # kept when given; none is required, so a record without them is stored as before.
    for key in OPTIONAL_FIELDS:
        if _text(f.get(key), 200):
            rec[key] = _text(f.get(key), 200)
    # Impact map (owner, 2026-12-23): route, size, basis, confidence and overlaps are read when given. A malformed one is
    # left out and named in the record result (impact_problems); it never refuses the finding.
    rec.update(im.parse_impact(f))
    return rec


def _figures(raw: Any) -> list[dict]:
    """Figures a record call gives: a measure, a value at a date and the source it was read from. Those that are not figures
    are left out (the record result names them); the call is never refused on them."""
    if not isinstance(raw, list):
        return []
    return [fig for fig in (im.parse_figure_fields(x) for x in raw[:40]) if fig]


# Round 20261209-072935 (GOLD 8df665f9): the lead wrote {name: "Goldman Sachs", target: "Gold $4,650 by 2027", what, evidence}; the
# institution and the figure it forecasts were there under other names. These names are read as source and value.
_BENCH_SOURCE = ("source", "name", "institution", "provider", "publisher")
_BENCH_VALUE = ("value", "target", "forecast", "level", "estimate", "range")


def _first(b: dict, keys: tuple[str, ...]) -> Any:
    return next((b[k] for k in keys if k in b and not isinstance(b[k], bool) and isinstance(b[k], (int, float, str))
                 and _text(b[k], 60) != ""), None)


def normalise_benchmark(b: Any) -> Any:
    """The benchmark with its institution under source and its figure under value, read from the other names they come in."""
    if not isinstance(b, dict):
        return b
    out = dict(b)
    for key, names in (("source", _BENCH_SOURCE), ("value", _BENCH_VALUE)):
        got = _first(b, names)
        if got is not None and _first(b, (key,)) is None:
            out[key] = got
    return out


def _benchmark(i: int, b: Any) -> dict:
    if not isinstance(b, dict):
        raise ValueError(f"benchmark {i} must be an object")
    value = _first(b, _BENCH_VALUE)
    if value is None:
        raise ValueError(f"benchmark {i}: value must be the forecast it states (a number, or a short range '3.85-4.10')")
    evidence = _text(b.get("evidence"), 300)
    if len(evidence) < 6:
        raise ValueError(f"benchmark {i}: evidence must be the URL or file it was read from")
    return {"source": _text(_first(b, _BENCH_SOURCE), 80) or "unnamed", "value": _text(value, 60),
            "what": _text(b.get("what"), 120), "evidence": evidence, **im.parse_bench_extra(b)}


def _benchmarks(raw: Any, rejected: list | None = None) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError("benchmarks must be a list of at most 12 objects {source, value, what, evidence}")
    return _keep_valid(raw, _benchmark, "benchmark", rejected)


def _probability_source(s: dict, label: str) -> str:
    """'market' or 'judgement' (the default). Owner rule (2026-11-27): a scenario's probability comes from market pricing
    where a market prices the event, and from the agent's researched judgement only where none does; a market probability
    needs the URL it was read from."""
    src = str(s.get("probability_source") or "judgement").strip().lower()
    if src not in ("market", "model", "judgement"):
        raise ValueError(f"{label}: probability_source must be 'market', 'model' or 'judgement'")
    if src == "market" and len(str(s.get("evidence") or "").strip()) < 6:
        raise ValueError(f"{label}: a market probability needs the URL of the pricing it was read from as evidence")
    if src == "model" and len(str(s.get("evidence") or "").strip()) < 6:
        raise ValueError(f"{label}: a model probability needs the call that produced it (for example "
                         "'recession_probability step 12') as evidence")
    return src


def _scenario_notes(raw: Any, dropped: list | None = None) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 6:
        raise ValueError("scenarios must be a list of at most 6 objects {name, probability, impact}")
    out = []
    for i, s in enumerate(raw, start=1):
        if not isinstance(s, dict):
            raise ValueError(f"scenario {i} must be an object")
        p = s.get("probability")
        if not isinstance(p, (int, float)) or isinstance(p, bool) or not 0 < p < 1:
            raise ValueError(f"scenario {i}: probability must be between 0 and 1")
        name, impact = _text(s.get("name"), 60), _text(s.get("impact"), 200)
        if name and not impact:
            # Round 20261202-133559 (SPX): the scenario carried scenario_forecast's own fields (shift_pct, why) and the map
            # record was refused for lacking "impact". The impact those fields state is read from them, not asked again.
            shift = _plain_number(s.get("shift_pct", s.get("shift")))
            if isinstance(shift, (int, float)) and not isinstance(shift, bool):
                unit = "% of the base median" if s.get("shift_pct") is not None else " in the series' units"
                impact = _text(f"{shift:+g}{unit}" + (f": {_text(s.get('why'), 120)}" if s.get("why") else ""), 200)
        if not name or not impact:
            raise ValueError(f"scenario {i}: give a name and the impact on the target (for example '+0.25 pp from May')")
        src = _probability_source(s, f"scenario {i}")
        out.append({"name": name, "probability": float(p), "impact": impact, "evidence": _text(s.get("evidence"), 300),
                    "probability_source": src})
    total = sum(s["probability"] for s in out)
    if total > 1 + 1e-9 and dropped is not None:
        # Round 20261202-020040 (EPL): the same record call, four findings and a benchmark with it, was refused four times for
        # scenario odds of 1.35, and the map was never recorded. The scenarios that fit within 1, in the order given, are kept;
        # the rest are named in the result, so the findings are not lost to a sum the lead can repair afterwards.
        kept, used = [], 0.0
        for s in out:
            if used + s["probability"] <= 1 + 1e-9:
                kept.append(s)
                used += s["probability"]
            else:
                dropped.append(s)
        return kept
    if total > 1 + 1e-9:
        # Round 20261201-135440 (GOLD): "Fed hikes" 0.7, "Fed holds" 0.25, "US recession" 0.11 and "geopolitical escalation"
        # 0.15 were refused twice with the same message, and the record was never made. The error says how to repair it.
        listed = ", ".join(f"{s['name']} {s['probability']:g}" for s in out)
        raise ValueError(f"scenario probabilities add to {total:.2f} ({listed}); they must add to at most 1, because "
                         "scenarios are other branches of one future and the rest is the base case. Keep the branches that "
                         "exclude each other (for example the policy outcomes), and record a risk that can happen alongside "
                         "them (a recession, an escalation) as a finding of its family, or fold it into one branch")
    return out


def coverage(findings: list[dict], benchmarks: list[dict], scenarios: list[dict]) -> dict:
    """What the record holds, as counts and names; whether that is enough for the question is not decided here."""
    fams = lambda keep: sorted({f["family"] for f in findings if keep(f)})
    return {"factors": fams(lambda f: True), "tested": fams(lambda f: f["kind"] == "tested"),
            "sized_and_timed": fams(lambda f: bool(re.search(r"\d", f.get("magnitude", "")) and f.get("lag"))),
            "with_counter_evidence": fams(lambda f: bool(f.get("counter"))),
            "benchmarks": len(benchmarks) + sum(1 for f in findings if f["kind"] == "benchmark"), "scenarios": len(scenarios)}


_MAP_KEYS = {"action", "target", "domain", "findings", "benchmarks", "scenarios", "title", "figures"}
_FINDING_LIST_ALIASES = ("records", "drivers", "factors")
_LIST_WRAP_KEYS = ("record", "records", "items")
_DROP_MAP_KEYS = ("goal", "horizon", "place", "driver_map", "as_of", "regime",
                  "coverage", "files", "manifest", "note", "run_id")


def _coerce_finding(raw: Any) -> Any:
    """Read the names live planners send for a finding. Kind defaults to researched: a missing word is not a test."""
    if not isinstance(raw, dict):
        return raw
    f = dict(raw)
    if not _text(f.get("family"), 60) and f.get("name"):
        f["family"] = f["name"]
    if not _text(f.get("signal"), 120):
        f["signal"] = f.get("latest_level") or f.get("measure") or f.get("family") or f.get("name")
    if not _text(f.get("evidence"), 300) and f.get("source"):
        f["evidence"] = f["source"]
    if not _text(f.get("evidence"), 300):
        basis = _text(f.get("basis"), 300)
        if basis and basis.lower() not in ("measured", "published", "judgement", "judgment"):
            f["evidence"] = basis
    if not _text(f.get("effect"), 300):
        f["effect"] = f.get("how_it_acts") or f.get("direction_on_gold") or ""
    if not f.get("direction") and f.get("direction_on_gold"):
        f["direction"] = f["direction_on_gold"]
    if not _text(f.get("kind"), 12):
        f["kind"] = "researched"
    if f.get("overlaps") in (None, "", []) and f.get("overlap") not in (None, "", []):
        f["overlaps"] = f["overlap"]
    if not f.get("lag") and f.get("timing"):
        f["lag"] = f["timing"]
    if not f.get("counter") and f.get("weakest_link"):
        f["counter"] = f["weakest_link"]
    if not f.get("confidence") and f.get("certainty"):
        f["confidence"] = f["certainty"]
    return f


def _unwrap_record_list(raw: Any, *also: str) -> Any:
    """A live planner wrapped a list as {record: [...]}. A dict that is itself one finding or benchmark stays as it is."""
    if not isinstance(raw, dict):
        return raw
    for key in _LIST_WRAP_KEYS + also:
        inner = raw.get(key)
        if isinstance(inner, list):
            return inner
    return raw


def _normalise_map_args(args: dict) -> dict:
    """Live missions refused records, drivers, a driver_map wrapper and a finding written at the top level."""
    out = {k: v for k, v in args.items() if k not in _DROP_MAP_KEYS}
    if "findings" not in out:
        for alias in _FINDING_LIST_ALIASES:
            if alias in out:
                out["findings"] = out.pop(alias)
                break
    leftover = {k: out.pop(k) for k in list(out) if k not in _MAP_KEYS}
    if leftover and "findings" not in out and ({"family", "signal", "evidence", "name", "source"} & set(leftover)):
        out["findings"] = [leftover]
        leftover = {}
    if leftover:
        raise ValueError(f"unknown arguments {sorted(leftover)}; allowed: action, target, domain, findings, benchmarks, "
                         "scenarios, title, figures")
    findings = out.get("findings")
    if isinstance(findings, dict):
        inner = _unwrap_record_list(findings, "findings")
        if inner is not findings:
            # China steel c781690c step 13: findings held the record list and the benchmarks and figures beside it.
            for lift in ("benchmarks", "figures", "scenarios"):
                if lift not in out and lift in findings:
                    out[lift] = findings[lift]
            findings = inner
        else:
            findings = [findings]
    if isinstance(findings, list):
        out["findings"] = [_coerce_finding(x) for x in findings]
    for key in ("benchmarks", "figures", "scenarios"):
        if key in out:
            out[key] = _unwrap_record_list(out[key], key)
    if out.get("findings") and not out.get("action"):
        out["action"] = "record"
    return out


def stored_map_args(args: Any) -> dict | None:
    """The names a stored driver_map call actually ran with. The ledger keeps the planner's original arguments, so a
    record sent as `records` or with action omitted is read the same way the tool read it. Unreadable args return None."""
    if not isinstance(args, dict):
        return None
    try:
        return _normalise_map_args(dict(args))
    except ValueError:
        return None


def _driver_map(args: dict, _key: str) -> dict[str, Any]:
    # The lead sends goal, horizon and place with every call (the same habit scenario_forecast had); they carry nothing this
    # tool reads, so they are dropped rather than refused (the record calls of 20261207-172038 were refused on them).
    args = _normalise_map_args(args)
    extra = sorted(set(args) - _MAP_KEYS)
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: action, target, domain, findings, benchmarks, scenarios, title, "
                         "figures")
    action = args.get("action", "plan")
    target = _text(args.get("target"), 300)
    domain = args.get("domain")
    if isinstance(domain, str):
        # Round 20261201-135440 (GOLD): "precious metal" was refused; the spelling with a space or hyphen names the same domain.
        domain = re.sub(r"[\s-]+", "_", domain.strip().lower()) or None
    if isinstance(domain, str) and domain not in dfam.DOMAINS:
        # Live AURATE 10e4fec9 (2026-12-25): domain "rates" was refused. The target already names the catalogue.
        domain = None
    if action == "plan":
        if not target:
            raise ValueError("plan needs target: the forecast asked for, in words (for example 'RBA cash rate, next 5 years')")
        p = dfam.plan(target, domain)
        return {**p, "advice": ("These are suggestions from a catalogue: use what fits this question, leave the rest, and add the "
                                "factors it does not list. Findings can be recorded with driver_map action record.")}
    if action != "record":
        raise ValueError("action must be plan (families, data and queries for the target) or record (the findings)")
    dom = domain or dfam.detect(target)
    rejected: list[str] = []
    findings = _findings(args.get("findings"), rejected)
    benchmarks = _benchmarks(args.get("benchmarks"), rejected)
    dropped: list[dict] = []
    scenarios = _scenario_notes(args.get("scenarios"), dropped)
    if not findings:
        raise ValueError("record needs findings: at least one {family, signal, kind, direction, effect, evidence}")
    cov = coverage(findings, benchmarks, scenarios)
    from prophet_agent.artifacts.fundamentals import build_driver_map
    figures = _figures(args.get("figures"))
    # The figures of this call that disagree with each other (the mission-wide check is in runtime.impact_map).
    call_figs = figures + [fig for fig in (im.figure_of(b) for b in benchmarks) if fig]
    clashes = [{k: v for k, v in c.items() if k != "_m"} for c in im.conflicts(call_figs)]
    problems = im.impact_problems(args.get("findings"), args.get("benchmarks"), args.get("figures"))
    title = _text(args.get("title"), 110) or f"What drives {target[:70] or 'the forecast'}"
    payload = {"title": title, "families": list(dict.fromkeys(f["family"] for f in findings)),
               "findings": findings, "benchmarks": benchmarks, "scenarios": scenarios}
    pack = build_driver_map(payload)
    if not pack.ok:
        raise ValueError("the driver map could not be built: " + str(pack.stderr)[-200:])
    return {"domain": dom, "coverage": cov, "findings": findings, "benchmarks": benchmarks, "scenarios": scenarios,
            "run_id": pack.run_id, "manifest": f"{pack.workdir}/manifest.json",
            "files": [{"path": o.path, "sha256": o.sha256, "bytes": o.bytes} for o in pack.outputs],
            "note": "each evidence is traced to a call in this mission; what cannot be traced is left out of the answer's driver table"} | (
        {"scenarios_not_recorded": [f"{x['name']} {x['probability']:g}" for x in dropped],
         "scenarios_note": "these scenarios were left out because the probabilities of all scenarios must add to at most 1 "
                           "(they are branches of one future); record a risk that can happen alongside the others as a finding "
                           "of its family, or fold it into one branch, then record again"} if dropped else {}) | (
        {"items_not_recorded": rejected,
         "items_note": "the other items were recorded; repair these and record them again"} if rejected else {}) | (
        {"figures": figures} if figures else {}) | (
        {"impact_conflicts": clashes,
         "impact_note": "these figures give different values for one measure on one date: settle which is right, or say they "
                        "may differ, before the answer states either"} if clashes else {}) | (
        {"impact_notes": problems,
         "impact_notes_note": "these impact fields were not recorded; the findings and figures above were"} if problems else {})


def _observe_map(result: dict) -> dict:
    if "coverage" not in result:
        return result
    return {k: v for k, v in result.items() if k not in ("findings",)} | {
        "findings": [f"{f['family']}: {f['signal']} ({f['kind']}, {f['direction']})" for f in result["findings"]],
        "files": [f["path"] for f in result.get("files", [])]}


def _pack_ref(value: Any) -> Any:
    """The pack's run id. Round 20261210-194700 (GOLD 65f61dbd): the lead passed the carry object forecast_report returned,
    {"file": "out/forecast.json", "run_id": ...}; its run_id names the pack exactly, so it is read, not refused."""
    if isinstance(value, dict) and isinstance(value.get("run_id"), str):
        return value["run_id"]
    return value


def _pack_input(run_id: Any) -> dict:
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise ValueError("pack must be the 32-character run_id of a forecast_report pack (one series)")
    path = SANDBOX_ROOT / run_id / "data" / "input.json"
    if not path.is_file():
        raise ValueError(f"run {run_id} has no forecast pack input; give the run_id forecast_report returned")
    d = json.loads(path.read_text(encoding="utf-8"))
    if not all(isinstance(d.get(k), list) and d.get(k) for k in ("point", "q10", "q90", "history")):
        raise ValueError(f"run {run_id} is not a single-series forecast pack (a panel pack is not supported); give the "
                         "run_id of a one-series forecast_report")
    return d


def _member_paths(scenarios: Any, run_id: Any, d: dict) -> Any:
    """Scenarios that name a candidate of the combination (path_of) get that candidate's median path as their shift from
    the delivered median (Mission 10, M10-6: shifts traced to a model output, not set by hand)."""
    if not isinstance(scenarios, list) or not any(isinstance(s, dict) and s.get("path_of") for s in scenarios):
        return scenarios
    path = SANDBOX_ROOT / str(run_id) / "data" / "members.json"
    members = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    out = []
    for s in scenarios:
        if not (isinstance(s, dict) and s.get("path_of")):
            out.append(s)
            continue
        name = str(s["path_of"])
        if name not in members:
            raise ValueError(f"path_of {name!r} is not a candidate of this pack's combination; candidates: "
                             f"{sorted(members) or 'none (the pack is not a combination)'}")
        m = members[name]
        if len(m) != len(d["point"]):
            raise ValueError(f"candidate {name!r} has {len(m)} steps and the pack {len(d['point'])}")
        t = {k: v for k, v in s.items() if k != "path_of"}
        t["shift_path"] = [float(a) - float(b) for a, b in zip(m, d["point"])]
        t.setdefault("why", f"the path of the {name} candidate in the combination")
        t.setdefault("evidence", f"forecast_report pack {run_id}, candidate {name}")
        out.append(t)
    return out


def _scenario_forecast(args: dict, _key: str) -> dict[str, Any]:
    from prophet_agent.artifacts.fundamentals import build_scenario_chart
    from prophet_agent.forecast import scenarios as sc
    # Round 20261206-233057, SPX: the lead sent "goal", which most forecasting tools take, was refused, and then finished
    # three times without the two scenario runs the fundamentals check needed. The scenarios carry their own evidence, so
    # the goal wording is read and dropped rather than refused.
    args = {k: v for k, v in args.items() if k not in ("goal", "target")}
    # The harness supplies the ids of the drivers this mission's driver_scan adopted (goal.py reads them from the ledger); a
    # planner value under the same key is replaced there, so only stored adoptions move a centre.
    tested_raw = args.pop("_tested", None) or []
    tested = {str(t).strip() for t in tested_raw if str(t).strip()} if isinstance(tested_raw, list) else set()
    # Mission 20: a call the harness makes (a relabelled or re-priced scenario) has its judgement probabilities fitted to the caps
    # and the divergence budget, and says so; a call from the lead is refused with the probabilities that fit.
    fit = args.pop("_fit", False) is True
    extra = sorted(set(args) - {"pack", "scenarios", "floor", "title", "unit", "seed"})
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: pack, scenarios, floor, title, unit, seed")
    if "pack" in args:
        args["pack"] = _pack_ref(args["pack"])
    d = _pack_input(args.get("pack"))
    h = len(d["point"])
    dates = d.get("future_dates") if isinstance(d.get("future_dates"), list) and len(d["future_dates"]) == h else None
    scen = sc.within_caps(sc.validate(_member_paths(args.get("scenarios"), args.get("pack"), d), h, dates,
                                      [float(v) for v in d["point"]]), fit=fit)
    knots = {0.1: d["q10"], 0.5: d["point"], 0.9: d["q90"]}
    if isinstance(d.get("q30"), list) and len(d["q30"]) == h and isinstance(d.get("q70"), list) and len(d["q70"]) == h:
        knots.update({0.3: d["q30"], 0.7: d["q70"]})
    scen, budget = sc.within_budget(knots, scen, tested, fit=fit)
    floor = args.get("floor")
    if floor is not None and (not isinstance(floor, (int, float)) or isinstance(floor, bool)):
        raise ValueError("floor must be a number (for example 0 for a rate or a price), or left out")
    seed = args.get("seed", 0)
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be a whole number")
    mixed = sc.mix(knots, scen, seed=seed, floor=None if floor is None else float(floor), tested=tested)
    title = _text(args.get("title"), 110) or (_text(d.get("title"), 80) + ": with scenarios")
    judgement = _judgement_weight(scen, mixed, knots, budget)
    note = ("Scenario-weighted forecast: the base pack's distribution with each scenario's shift applied from its start, "
            "weighted by its probability (base case " + f"{100 * mixed['base_case_probability']:.0f}%). "
            + "; ".join((f"{s['name']} {100 * s['probability']:.0f}% ({s['probability_source']}): held, stated "
                         f"{s['stated_last_shift']:+.3g} by the end, no adopted driver so the centre does not move") if s.get("gated")
                        else f"{s['name']} {100 * s['probability']:.0f}% ({s['probability_source']}): {s['last_shift']:+.3g} by the end"
                        for s in mixed["scenarios"]))[:600]
    payload = {"history": d["history"], "dates": d.get("dates"), "future_dates": dates, "point": mixed["point"],
               "q10": mixed["quantiles"]["0.1"], "q90": mixed["quantiles"]["0.9"], "quantiles": mixed["quantiles"],
               "base_point": d["point"], "base_q10": d["q10"], "base_q90": d["q90"], "scenarios": mixed["scenarios"],
               "title": title, "note": note, "unit": _text(args.get("unit") or d.get("unit"), 40)}
    pack = build_scenario_chart(payload)
    if not pack.ok:
        raise ValueError("the scenario chart could not be built: " + str(pack.stderr)[-200:])
    fc = {"point": mixed["point"], "quantiles": mixed["quantiles"], **({"future_dates": dates} if dates else {})}
    rows = [{"step": i + 1, **({"date": dates[i]} if dates else {}), "median": mixed["point"][i],
             "q10": mixed["quantiles"]["0.1"][i], "q90": mixed["quantiles"]["0.9"][i]} for i in range(h)]
    held = [s["name"] for s in mixed["scenarios"] if s.get("gated")]
    return {"forecast": fc, "pack": args["pack"], "scenarios": [{k: s.get(k) for k in ("name", "probability", "probability_source",
                                                                                       "start", "last_shift", "stated_last_shift",
                                                                                       "gated", "driver", "why", "evidence")}
                                                                for s in mixed["scenarios"]],
            "centre_gate": {"tested_drivers": sorted(tested), "held": held,
                            "note": ("the shifts of " + ", ".join(held) + " are held: no driver adopted out of sample backs them, so "
                                     "they widen the range but do not move the centre" if held else
                                     "every shift is backed by an adopted driver; the centre moves by the stated shifts")},
            "judgement_weight": judgement,
            "base_case_probability": mixed["base_case_probability"], "weighted_last_shift": mixed["weighted_last_shift"],
            "end": {"q10": rows[-1]["q10"], "median": rows[-1]["median"], "q90": rows[-1]["q90"],
                    **({"date": dates[-1]} if dates else {})},
            "base_end": {"q10": d["q10"][-1], "point": d["point"][-1], "q90": d["q90"][-1]},
            "table": rows if h <= 60 else rows[:5] + rows[-5:],
            "run_id": pack.run_id, "manifest": f"{pack.workdir}/manifest.json",
            "files": [{"path": o.path, "sha256": o.sha256, "bytes": o.bytes} for o in pack.outputs],
            "deliverables": "scenario_forecast.png and .svg (chart), .csv and .json (table); this range is now the "
                            "delivered one: quote end.q10 and end.q90 for the range at the end of the horizon"}


def fit_scenario_args(args: dict, tested: set[str] | None = None) -> dict:
    """The scenario_forecast arguments with each judgement probability lowered to what the caps and the divergence budget allow,
    for a call the harness writes (a relabelled or re-priced scenario), so the stored arguments are the probabilities applied.
    Arguments that cannot be checked here are returned unchanged; the tool then refuses or fits them itself."""
    from prophet_agent.forecast import scenarios as sc
    raw = args.get("scenarios")
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        return args
    try:
        d = _pack_input(_pack_ref(args.get("pack")))
        h = len(d["point"])
        dates = d.get("future_dates") if isinstance(d.get("future_dates"), list) and len(d["future_dates"]) == h else None
        scen = sc.within_caps(sc.validate(_member_paths(raw, _pack_ref(args.get("pack")), d), h, dates,
                                          [float(v) for v in d["point"]]), fit=True)
        knots = {0.1: d["q10"], 0.5: d["point"], 0.9: d["q90"]}
        scen, _ = sc.within_budget(knots, scen, tested, fit=True)
    except Exception:                 # noqa: BLE001 - left for the tool to refuse with its own message
        return args
    if len(scen) != len(raw) or all(abs(float(s["probability"]) - float(r.get("probability") or 0)) < 1e-9
                                    for s, r in zip(scen, raw)):
        return args
    # Audit 2026-12-09 (E7): the stored arguments kept only the lowered probability, so the ledger lost what was stated.
    return {**args, "scenarios": [{**r, "probability": s["probability"],
                                   **({"stated_probability": s["stated_probability"]} if "stated_probability" in s
                                      and abs(float(s["probability"]) - float(r.get("probability") or 0)) >= 1e-9 else {})}
                                  for s, r in zip(scen, raw)]}


def _judgement_weight(scen: list[dict], mixed: dict, knots: dict, budget: dict) -> dict[str, Any]:
    """What judgement holds in this run and how far it moves the forecast, written beside the result and into the adjustment
    ledger, so a scored record can later earn judgement more or less weight (Mission 20, stage zero)."""
    from prophet_agent.forecast import scenarios as sc
    judged = [s for s in scen if s.get("probability_source", "judgement") == "judgement"]
    def _sign(s: dict) -> int:
        # A path scenario points the way its mean shift points (code review 2026-12-09: paths were left out of the test).
        v = sum(s.get("shift_path") or [0]) if s.get("kind") == "path" else s.get("shift", 0)
        return (v > 0) - (v < 0)
    signs = {_sign(s) for s in judged}
    tails = sc.tail_move(knots, mixed["quantiles"])
    capped = [{"name": s["name"], "stated": s["stated_probability"], "applied": s["probability"]}
              for s in scen if "stated_probability" in s]
    out = {"stage": "prior",
           "judgement_total": round(sum(s["probability"] for s in judged), 4),
           "base_case": round(mixed["base_case_probability"], 4),
           "caps": {"base_floor": sc.BASE_FLOOR, "judgement_total": sc.JUDGEMENT_CAP, "judgement_each": sc.JUDGEMENT_BRANCH_CAP},
           **budget,
           "tails_moved_share": round(tails, 3),
           "note": ("judgement probabilities are a prior, not a finding: no scored record of judgement exists yet, so they are "
                    f"capped (base case at least {sc.BASE_FLOOR:.0%}, judgement at most {sc.JUDGEMENT_CAP:.0%} in total and "
                    f"{sc.JUDGEMENT_BRANCH_CAP:.0%} each, divergence from the base at most {sc.DIVERGENCE_BUDGET} nats)")}
    if capped:
        out["capped"] = capped
        out["note"] += "; " + ", ".join(f"{c['name']} {c['stated']:g} lowered to {c['applied']:g}" for c in capped)
    if tails > sc.TAIL_MOVE_SHARE:
        out["tails_need_reason"] = (f"the 10th or 90th percentile moved by {tails:.0%} of the base 10-90 width; say in the "
                                    "answer which scenario moves the tail and why")
    if len(judged) >= 2 and len(signs) == 1:
        out["one_direction"] = ("every judgement shift points the same way; one-sided judgement is a known bias, so name the "
                                "evidence for the other side or say none was found")
    return out


def _observe_scenario(result: dict) -> dict:
    if "forecast" not in result:
        return result
    out = {k: v for k, v in result.items() if k != "forecast"}
    out["files"] = [f["path"] for f in result.get("files", [])]
    return out


def driver_map_tool() -> Tool:
    return Tool("driver_map", _driver_map, idempotent=True, observe=_observe_map)


def scenario_forecast_tool() -> Tool:
    return Tool("scenario_forecast", _scenario_forecast, idempotent=True, observe=_observe_scenario)


DRIVER_MAP_SPEC = {
    "name": "driver_map",
    "title": "Driver map",
    "activity": "Mapping what drives the forecast",
    "description": "What moves an outcome, with evidence. action record writes the driver map (driver_map.csv, .json, .png, "
                   ".svg) from findings, benchmarks and scenarios, each with its evidence (the URL, file or run id of the call "
                   "that found or tested it). A finding can name any factor, economic, political, social or otherwise. Record "
                   "again as findings arrive; the newest entry per family and signal counts. action plan, with target (the "
                   "question in words), looks up a catalogue for common targets (interest rates, jobs, inflation, metals, "
                   "shares, currencies, housing, elections, sport and others): suggested driver families, the data series that "
                   "measure them, search queries, and benchmark forecasts to compare with.",
    "args": {
        "action": "plan (default) or record",
        "target": "the forecast asked for, in words (for example 'RBA cash rate, next 5 years')",
        "domain": "optional domain name, to override the one read from the target",
        "findings": "record: list of {family (the factor, in a few words), signal (what was found, with its figure "
                    "and date), kind ('researched' read in a source, 'tested' measured against the target by a covariate "
                    "backtest, lead-lag or regression, 'benchmark'), direction ('up', 'down', 'mixed', 'none': its push "
                    "on the target), effect (size and timing in words or numbers), evidence (URL, file name or run id); "
                    "optional lens (economic, political, social or any word that fits), magnitude (the size of the push, as the source "
                    "states it), magnitude_kind ('effect' when magnitude is the push on the target, 'level' when it is a current "
                    "observed value of the driver, which is not the push), lag (when it lands), counter (evidence against it), trigger (the dated observable that would "
                    "change the view), route (the steps from cause to effect, in order, as a list), size ({low, high, point, unit, "
                    "horizon} or {not_sized: the reason}), basis ('measured' only when a test call of this mission printed the "
                    "evidence, 'published' when a page this mission read gives the figure, else 'judgement'), confidence ('high', "
                    "'medium' or 'low') with confidence_reason, overlaps (the family names of factors that share a channel with "
                    "this one, so an effect is not counted twice), measure (the figure this factor relies on, named as in figures)}",
        "benchmarks": "record: list of {source (for example 'RBA SMP November 2026'), value (its forecast of the target, "
                      "the figures exactly as the page writes them), what (measure and date), evidence (the URL, or the "
                      "call's tool, step and source id such as 'web_research step 8, source S7'); optional measure, place, "
                      "unit, as_of and definition, so the figure can be compared with others on the same date}. A value whose figures "
                      "are not written on a page this mission read, or whose page is dated before the data's last point, "
                      "is left out of the map",
        "figures": "record: list of {measure (for example 'RBA cash rate target'), place, unit, as_of (the date the value holds), "
                   "value (one number as the source writes it), source (URL or file), definition}. The same measure at the same "
                   "date with different values is shown as a conflict; a figure with no source or value is left out",
        "scenarios": "record: list of {name, probability (0 to 1), impact (on the target, in words and numbers), evidence, "
                     "probability_source ('market' when the probability is read from market pricing such as a rate tracker, futures or outright odds, with that URL as evidence; 'model' when it is read from a model with a record, such as recession_probability, citing that call; 'judgement' when neither prices it)}",
        "title": "optional chart title",
    },
}

SCENARIO_FORECAST_SPEC = {
    "name": "scenario_forecast",
    "title": "Scenario forecast",
    "activity": "Weighing the scenarios into the forecast",
    "description": "Apply political, policy, geopolitical or economic scenarios to a delivered forecast_report pack and "
                   "mix them by probability into one distribution. Each scenario shifts the base forecast from its start "
                   "(a step number or a date such as '2027-03'), reached over ramp steps, held or faded after end, with "
                   "its own uncertainty; the rest of the probability is the base case. Writes scenario_forecast.png and "
                   ".svg (history, base pack, each scenario's path, the weighted median and 10 to 90 range), .csv and "
                   ".json. The weighted range becomes the delivered range: quote its end.q10 and end.q90. Use it for "
                   "event risks the history cannot show (a signalled rate move, tariffs, an election, a war, a budget).",
    "args": {
        "pack": "run_id of the forecast_report pack to build on (one series)",
        "scenarios": "list of 1 to 6 {name, probability (0 to 1; together at most 0.5, so the base case stays the most likely outcome; a judgement probability at most 0.10 each and 0.25 together, and the judgement scenarios together may move the forecast at most 0.05 nats from the base), shift (in the series' units, "
                     "for example 0.25) or shift_pct (per cent of the base median, for example -8) or path_of (the name of "
                     "a candidate of the pack's combination, for example 'market_path' or 'vacancy_model': the scenario "
                     "follows that candidate's median path) or hold_at (the value the series holds at from start, for "
                     "example the current cash rate for 'the bank holds'), start (step or date, "
                     "default 1), ramp (steps to reach the full shift, default 1), end (optional step or date after which "
                     "it fades), shift_sd (uncertainty of the shift as a share of it, default 0.3), band_scale (0.5 to 3, "
                     "default 1; the spread scales only while the scenario's shift is in force, from start to end, with the same "
                     "ramp and fade), driver (the id of the driver_scan row the shift comes from; the shift moves the centre only when that driver was adopted by driver_scan in this mission, out of sample, otherwise the shift is held: no mean move, and a zero-mean spread of its size is added), why (one line), evidence (required: the URL or run id of the tool output the shift is read from, which the finish check looks for in this mission's calls; path_of fills it), a shift of 0 is refused, probability_source ('market' when the probability is read from market pricing such as a rate tracker, futures or outright odds, with that URL as evidence; 'model' when it is read from a model with a record, such as recession_probability, citing that call; 'judgement' when neither prices it)}",
        "floor": "optional lower bound for the values (0 for a rate or a price)",
        "title": "optional chart title",
        "unit": "optional unit label",
        "seed": "optional random seed (default 0)",
    },
}
