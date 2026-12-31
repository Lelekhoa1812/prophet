"""The impact map: each indirect factor of a forecast with its route to the target, direction, size (or why it is not sized),
basis, confidence and overlaps, and the figures that a mission gives different values for.

Motivation vs Logic
Motivation (owner, 2026-12-23): a driver map named the factors but rarely sized them. In one mission the same RBA cash rate
appeared as 4.35, 4.83 and 4.85 with nothing comparing them, and most social and political rows said "not sized". The owner
approved an impact map: for each factor, its route, direction, size, source, how sure Prophet is, and a flag where one measure
has different values.
Logic: the model decides which factors matter, and writes them into driver_map records (the same record call, extended with
optional fields). This module only keeps the structure, reads the fields a record holds, checks that the references it names
exist, and compares numbers. It never chooses a topic, never counts a factor, and never refuses a finish: a malformed impact
field is dropped and reported as a note. A record written before these fields existed loads as an older record.

Basis rule: a size is shown as measured or published only when the evidence it names is printed by a call of this mission
(a test call for measured). Otherwise it is shown as judgement, with the reason.
"""
from __future__ import annotations

import re
from datetime import datetime
from itertools import combinations
from typing import Any

IMPACT_KEYS = ("route", "size", "basis", "confidence", "overlaps", "measure")
BASES = ("measured", "published", "judgement")
CONFIDENCE = ("high", "medium", "low")
DIRECTION_WORD = {"up": "Up", "down": "Down", "mixed": "Mixed", "none": "Unclear"}
MAX_ROUTE = 8
MAX_OVERLAPS = 8
_MEASURED = ("measured", "measure", "tested")
_PUBLISHED = ("published", "estimate", "official", "source")
_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%d/%m/%Y", "%Y-%m", "%B %Y", "%b %Y")
_UNITS = {"%": "%", "per cent": "%", "percent": "%", "pp": "pp", "ppt": "pp", "percentage points": "pp",
          "percentage point": "pp", "percentage points (pp)": "pp"}
_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _text(v: Any, n: int) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:n]


def _key(v: Any) -> str:
    return _text(v, 200).lower()


def _family(v: Any) -> str:
    # The same name a driver_map finding is stored under (fundamentals_tool._finding).
    return re.sub(r"[\s-]+", "_", _text(v, 60).lower().removeprefix("other:"))


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = _NUMBER.search(v.replace("\u2212", "-").replace(",", ""))
        return float(m.group(0)) if m else None
    return None


def _route(raw: Any) -> list[str]:
    if isinstance(raw, str):
        steps = re.split(r"\s*(?:->|\u2192)\s*", raw)
    elif isinstance(raw, list):
        steps = raw
    else:
        return []
    out = [_text(s, 160) for s in steps if _text(s, 160)]
    return out[:MAX_ROUTE]


def _size(raw: Any) -> dict | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        t = _text(raw, 240)
        if not t:
            return None
        return {"sized": True, "text": t} if re.search(r"\d", t) else {"sized": False, "reason": t}
    if not isinstance(raw, dict):
        return None
    reason = _text(raw.get("not_sized"), 240)
    if reason:
        return {"sized": False, "reason": reason}
    low, high, point = _num(raw.get("low")), _num(raw.get("high")), _num(raw.get("point"))
    text = _text(raw.get("text"), 240)
    if low is None and high is None and point is None:
        if text and re.search(r"\d", text):
            return {"sized": True, "text": text}
        return {"sized": False, "reason": text or "no figure given"}
    return {"sized": True, "low": low, "high": high, "point": point, "unit": _text(raw.get("unit"), 40),
            "horizon": _text(raw.get("horizon"), 80), "text": text}


def _basis(raw: Any) -> str | None:
    t = _text(raw, 120).lower()
    if not t:
        return None
    if "judg" in t:
        return "judgement"
    word = re.match(r"[a-z]+", t)
    w = word.group(0) if word else ""
    if w in _MEASURED:
        return "measured"
    if w in _PUBLISHED:
        return "published"
    return None


def _confidence(raw: Any) -> str | None:
    word = re.match(r"[a-z]+", _text(raw, 40).lower())
    return word.group(0) if word and word.group(0) in CONFIDENCE else None


def parse_impact(f: Any) -> dict:
    """The impact fields a finding holds, read from its record. Only the fields given and understood are returned, so a
    record without them comes back as {} and its stored shape does not change."""
    if not isinstance(f, dict):
        return {}
    out: dict[str, Any] = {}
    route = _route(f.get("route"))
    if route:
        out["route"] = route
    size = _size(f.get("size"))
    if size is not None:
        out["size"] = size
    basis = _basis(f.get("basis")) if f.get("basis") is not None else None
    if basis:
        out["basis"] = basis
    conf = _confidence(f.get("confidence")) if f.get("confidence") is not None else None
    if conf:
        out["confidence"] = conf
        reason = _text(f.get("confidence_reason"), 200)
        if reason:
            out["confidence_reason"] = reason
    overlaps = f.get("overlaps")
    if isinstance(overlaps, list):
        names = [_family(o) for o in overlaps if _family(o)]
        if names:
            out["overlaps"] = list(dict.fromkeys(names))[:MAX_OVERLAPS]
    elif isinstance(overlaps, str) and _family(overlaps):
        out["overlaps"] = [_family(overlaps)]
    measure = _text(f.get("measure"), 120)
    if measure:
        out["measure"] = measure
    return out


def parse_figure_fields(raw: Any) -> dict | None:
    """A figure as stored: a measure, the place, unit, date, value, source and definition as the record gives them. A figure
    needs a measure and a value; without them it is not a figure and None is returned."""
    if not isinstance(raw, dict):
        return None
    measure = _text(raw.get("measure"), 120)
    value = raw.get("value")
    if not measure or value is None or _text(value, 60) == "":
        return None
    src = _text(raw.get("source") or raw.get("evidence"), 300)
    out = {"measure": measure, "value": _text(value, 60), "source": src}
    for k, n in (("place", 80), ("unit", 40), ("as_of", 40), ("definition", 160)):
        t = _text(raw.get(k) if k != "as_of" else (raw.get("as_of") or raw.get("date")), n)
        if t:
            out[k] = t
    return out


def figure_of(raw: Any) -> dict | None:
    """A stored figure from a figure or a benchmark record (a benchmark's source is its institution, and its evidence the URL
    it was read from, so the two are shown together)."""
    if isinstance(raw, dict) and raw.get("evidence"):
        src = _text(raw.get("source"), 120)
        raw = {**raw, "source": f"{src} {raw['evidence']}".strip() if src else raw["evidence"]}
    return parse_figure_fields(raw)


def parse_bench_extra(b: Any) -> dict:
    """The optional measure fields a benchmark may carry, so its figure can be compared (not required)."""
    if not isinstance(b, dict):
        return {}
    got = parse_figure_fields({"measure": b.get("measure"), "value": "x", "source": "x", "place": b.get("place"),
                               "unit": b.get("unit"), "as_of": b.get("as_of") or b.get("date"),
                               "definition": b.get("definition")})
    if not got:
        return {}
    return {k: got[k] for k in ("measure", "place", "unit", "as_of", "definition") if k in got}


def _value(text: str) -> tuple[float | None, int]:
    """A single number and its decimal places, or (None, 0) for a range or words."""
    t = text.replace("\u2212", "-").replace(",", "")
    nums = _NUMBER.findall(t)
    if len(nums) != 1:
        return None, 0
    dec = len(nums[0].split(".")[1]) if "." in nums[0] else 0
    return float(nums[0]), dec


def _iso(raw: Any) -> str:
    t = _text(raw, 40)
    if not t:
        return ""
    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(t, fmt)
        except ValueError:
            continue
        return d.strftime("%Y-%m-%d" if "%d" in fmt else "%Y-%m")
    return t.lower()


def _unit(raw: Any) -> str:
    t = _text(raw, 40).lower()
    return _UNITS.get(t, t)


def conflicts(figs: list[dict]) -> list[dict]:
    """The same measure, unit and date with values that differ beyond rounding. Different dates are not compared. Different
    places or definitions, both stated, are different measures and are not compared; when either is unknown the pair is listed
    and marked may differ. A range is not compared (it is named in the notes)."""
    rows = []
    items = []
    for f in figs:
        if not isinstance(f, dict):
            continue
        num, dec = _value(str(f.get("value", "")))
        if num is None:
            continue
        items.append({"f": f, "num": num, "dec": dec, "m": _key(f.get("measure")), "u": _unit(f.get("unit")),
                      "d": _iso(f.get("as_of")), "p": _key(f.get("place")), "def": _key(f.get("definition"))})
    for a, b in combinations(items, 2):
        if a["m"] != b["m"] or a["u"] != b["u"] or not a["d"] or a["d"] != b["d"]:
            continue
        if a["p"] and b["p"] and a["p"] != b["p"]:
            continue
        if a["def"] and b["def"] and a["def"] != b["def"]:
            continue
        tol = 0.5 * 10 ** -min(a["dec"], b["dec"])
        if abs(a["num"] - b["num"]) <= tol + 1e-9:
            continue
        may = not (a["def"] and b["def"]) or not (a["p"] and b["p"])
        fa, fb = a["f"], b["f"]
        label = _text(fa.get("measure"), 120) + (f" ({_text(fa.get('place'), 80)})" if fa.get("place") else "")
        when = _text(fa.get("as_of"), 40)
        note = (f"{label} at {when}: {_text(fa.get('value'), 60)} ({_text(fa.get('source'), 120) or 'no source'}) and "
                f"{_text(fb.get('value'), 60)} ({_text(fb.get('source'), 120) or 'no source'}) differ beyond rounding.")
        if may:
            note += " They may differ in definition or place, which is not stated on both sides: settle which is right, or say they may differ."
        rows.append({"measure": _text(fa.get("measure"), 120), "place": _text(fa.get("place"), 80),
                     "unit": _text(fa.get("unit"), 40), "as_of": when,
                     "values": [{"value": _text(fa.get("value"), 60), "source": _text(fa.get("source"), 300),
                                 "definition": _text(fa.get("definition"), 160)},
                                {"value": _text(fb.get("value"), 60), "source": _text(fb.get("source"), 300),
                                 "definition": _text(fb.get("definition"), 160)}],
                     "may_differ": may, "note": note, "_m": a["m"]})
    return rows


def impact_problems(findings: Any, benchmarks: Any, figures: Any) -> list[str]:
    """Notes on the impact fields of a record call that were dropped or not read. They never refuse the call."""
    notes = []
    for i, f in enumerate(findings if isinstance(findings, list) else [], start=1):
        if not isinstance(f, dict):
            continue
        if f.get("route") not in (None, "", []) and not _route(f.get("route")):
            notes.append(f"finding {i}: route is not a list of steps (cause to effect); not recorded")
        if f.get("size") not in (None, "") and _size(f.get("size")) is None:
            notes.append(f"finding {i}: size is not readable; not recorded")
        if f.get("basis") is not None and _basis(f.get("basis")) is None:
            notes.append(f"finding {i}: basis must be measured, published or judgement; not recorded")
        if f.get("confidence") is not None and _confidence(f.get("confidence")) is None:
            notes.append(f"finding {i}: confidence must be high, medium or low; not recorded")
        if f.get("overlaps") not in (None, "", []) and not parse_impact({"overlaps": f.get("overlaps")}).get("overlaps"):
            notes.append(f"finding {i}: overlaps must be a list of family names; not recorded")
    if figures not in (None, "", []) and not isinstance(figures, list):
        notes.append("figures must be a list of {measure, place, unit, as_of, value, source, definition}; none recorded")
    for i, fig in enumerate(figures if isinstance(figures, list) else [], start=1):
        if parse_figure_fields(fig) is None:
            notes.append(f"figure {i}: needs a measure, a value and a source; not recorded")
    for i, b in enumerate(benchmarks if isinstance(benchmarks, list) else [], start=1):
        if isinstance(b, dict) and parse_bench_extra(b).get("measure") and not _iso(b.get("as_of") or b.get("date")):
            notes.append(f"benchmark {i}: measure without an as_of date, so it is not compared with other figures")
    return notes


def _basis_for(f: dict, traced: bool, test_traced: bool) -> tuple[str | None, str]:
    """The basis shown: the recorded one when its evidence holds it, else judgement with the reason."""
    size = f.get("size")
    if not isinstance(size, dict) or not size.get("sized"):
        return None, ""
    rec = f.get("basis")
    if rec == "measured":
        if test_traced:
            return "measured", ""
        return "judgement", "recorded as measured, but no test call of this mission prints its evidence"
    if rec == "published":
        if traced:
            return "published", ""
        return "judgement", "recorded as published, but its evidence is not in a call of this mission"
    if rec == "judgement":
        return "judgement", ""
    return "judgement", "no basis recorded"


def _size_view(size: Any, older: bool) -> dict:
    if not isinstance(size, dict):
        return {"sized": False, "reason": "not recorded (an older record)" if older else "no size recorded"}
    if not size.get("sized"):
        return {"sized": False, "reason": size.get("reason", "")}
    if "low" in size or "high" in size or "point" in size:
        lo, hi, pt = size.get("low"), size.get("high"), size.get("point")
        if lo is not None and hi is not None:
            figure = f"{lo:g} to {hi:g}"
        elif pt is not None:
            figure = f"{pt:g}"
        else:
            figure = f"{lo if lo is not None else hi:g}"
        text = f"{figure} {size.get('unit', '')}".strip() + (f", {size['horizon']}" if size.get("horizon") else "")
        return {"sized": True, "text": text, "low": lo, "high": hi, "point": pt, "unit": size.get("unit", ""),
                "horizon": size.get("horizon", "")}
    return {"sized": True, "text": size.get("text", "")}


def build(findings: list[dict], figs: list[dict], traced_of, test_traced_of, empty_note: str = "",
          unfound_of=lambda finding: []) -> dict:
    """The map from the mission's records. ``findings`` are the latest record per family and signal; ``figs`` the figures and
    benchmark figures; ``traced_of(evidence)`` and ``test_traced_of(evidence)`` tell whether a call of the mission prints it."""
    notes: list[str] = []
    families = {f["family"] for f in findings}
    rows = []
    step_owners: dict[str, list[str]] = {}
    for f in findings:
        older = not any(k in f for k in IMPACT_KEYS)
        traced = bool(traced_of(f.get("evidence", "")))
        test_traced = bool(test_traced_of(f.get("evidence", "")))
        basis, basis_note = _basis_for(f, traced, test_traced)
        overlaps = [{"family": o, "known": o in families} for o in f.get("overlaps", [])]
        for o in overlaps:
            if not o["known"]:
                notes.append(f"{f['family']}: overlap {o['family']} names no recorded factor")
        for step in f.get("route", []):
            step_owners.setdefault(_key(step), []).append(f["family"])
        if not traced:
            notes.append(f"{f['family']}: its evidence is not found in a call of this mission; check it before it is relied on")
        row = {"family": f["family"], "name": f.get("name") or f["family"].replace("_", " "), "kind": f.get("lens") or "", "signal": f.get("signal", ""),
               "direction": f.get("direction", "none"), "direction_word": DIRECTION_WORD.get(f.get("direction", "none"), "Unclear"),
               "route": list(f.get("route", [])), "size": _size_view(f.get("size"), older), "basis": basis, "basis_recorded": f.get("basis"),
               "basis_note": basis_note, "evidence": f.get("evidence", ""), "evidence_kind": f.get("kind", ""),
               "traced": traced, "unfound": unfound_of(f), "confidence": f.get("confidence"), "confidence_reason": f.get("confidence_reason", ""),
               "would_change": f.get("trigger", ""), "counter": f.get("counter", ""), "overlaps": overlaps,
               "measure": f.get("measure", ""), "in_conflict": False, "older_record": older}
        rows.append(row)
    for step, owners in step_owners.items():
        owners = list(dict.fromkeys(owners))
        for a, b in combinations(owners, 2):
            declared = any(o["family"] == b for r in rows if r["family"] == a for o in r["overlaps"]) or \
                any(o["family"] == a for r in rows if r["family"] == b for o in r["overlaps"])
            if not declared:
                notes.append(f"{a} and {b} both reach the target through '{step}': count it once, or declare the overlap")
    rows_conflicts = conflicts(figs)
    measures_in_conflict = {c["_m"] for c in rows_conflicts}
    for r in rows:
        r["in_conflict"] = bool(r["measure"]) and _key(r["measure"]) in measures_in_conflict
    for c in rows_conflicts:
        c.pop("_m", None)
    lead = lead_note({"conflicts": rows_conflicts})
    counts = {"factors": len(rows), "sized": sum(1 for r in rows if r["size"].get("sized")),
              "measured": sum(1 for r in rows if r["basis"] == "measured"),
              "published": sum(1 for r in rows if r["basis"] == "published"),
              "judgement": sum(1 for r in rows if r["basis"] == "judgement"),
              "older_records": sum(1 for r in rows if r["older_record"]), "untraced": sum(1 for r in rows if not r["traced"]),
              "figures": len(figs), "conflicts": len(rows_conflicts)}
    return {"empty": not rows, "factors": rows, "conflicts": rows_conflicts, "notes": notes or ([] if rows else [empty_note]),
            "counts": counts, "lead_note": lead}


def lead_note(impact: dict) -> str | None:
    """A note for the lead to settle before it answers. None when no figure is given two values."""
    cs = impact.get("conflicts") or []
    if not cs:
        return None
    parts = " ".join(c["note"] for c in cs[:5])
    return (f"Figures disagree in this mission ({len(cs)}). {parts} Settle which value the answer uses and say so, or state "
            "that the two may differ.")


def impact_map_for(history: Any, goal: str = "") -> dict:
    """The impact map of a mission, read from its stored history (a finished mission). Reads only; it changes nothing and
    refuses nothing. Records of the same family and signal count once, the newest entry (driver_state's rule)."""
    from prophet_agent.runtime import grounding, prediction_quality as pq
    from prophet_agent.runtime.contracts import _ok_result

    ds = pq.driver_state(history, goal)
    flat = ds["flat"]
    figs_by_key: dict[tuple, dict] = {}
    for h in flat:
        if _ok_result(h, "driver_map") is None or not isinstance(h.get("args"), dict):
            continue
        from prophet_agent.tools.fundamentals_tool import stored_map_args
        mapped = stored_map_args(h["args"])
        if mapped is None or mapped.get("action") != "record":
            continue
        for raw in mapped.get("figures") or []:
            fig = parse_figure_fields(raw)
            if fig:
                k = (_key(fig["measure"]), _key(fig.get("place")), _unit(fig.get("unit")), _iso(fig.get("as_of")),
                     _key(fig.get("source")))
                figs_by_key[k] = fig
    bench_figs = [fig for b in ds["benches"].values() for fig in [figure_of(b)] if fig]
    all_figs = list(figs_by_key.values()) + bench_figs
    findings = list(ds["findings"].values())
    if not findings and not all_figs:
        return build([], [], lambda e: False, lambda e: False,
                     empty_note="No driver map was recorded in this mission.")
    texts, test_texts = ds["texts"], ds["test_texts"]

    def unfound(f: dict) -> list[str]:
        """The figures of a row's signal that the calls behind its own evidence do not print; [] when no call is found.

        Corpus review 2026-12-31: rows stated a Fed funds rate and a borrowing cut their sources did not, and only the
        source itself was ever checked. A mark, never a refusal."""
        evidence = f.get("evidence", "")
        cited = [h for h, t in zip(ds["calls"], texts) if pq._traced(evidence, [t])] + pq._cited_calls(evidence, history)
        return grounding.unverified(f.get("signal", ""), cited, goal, None) if cited else []

    return build(findings, all_figs,
                 lambda e: pq._finding_traced(e, texts, history),
                 lambda e: pq._traced(e, test_texts), unfound_of=unfound)
