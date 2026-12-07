"""Driver validity: what a finished answer says about each driver is held to what the mission measured.

Motivation vs Logic
Motivation (Mission 19, owner 2026-12-07: "predictions must account for indirect and fundamental factors with higher validity and
depth"). Replaying the stored answers of the last completed missions (docs/prophet/AGENT_PLATFORM_MISSION_19.md) showed the
driver sections were narrated more often than measured:
- GOLD 9fd7fbd6 wrote "Real rates ... Won: MASE gain 0.12, correlation -0.31" and "Dollar ... Won" while the stored driver scan
  scored the same drivers at -2.3 % ("no evidence") and -6.6 % ("harmful"); no -0.31 exists in any stored result.
- GOLD 9fd7fbd6 wrote "GPR ... low regime, 11th percentile" where risk_regime stored 59th percentile, regime mid, and
  "event study shows +$100-300/oz" where the stored study says measured: false.
- AURATE 368e2665 wrote "Unemployment 4.1 % Oct 2026" where the event calendar had read the ABS release at 4.9 %.
- Families recorded as "not retrieved" still counted as researched, so a 14-family pass held four families with a dated figure.
Logic: everything here reads the ledger only (no model call) and is replay-stable.
1. ``check_driver_test_claims`` / ``fix_driver_test_claims``: a line that says a driver won or improved the forecast must match a
   stored driver_scan row that was adopted; otherwise the line is rewritten to the stored verdict.
2. ``check_risk_readings`` / ``fix_risk_readings``: a percentile or regime written beside GPR or EPU must match the stored
   risk_regime reading, and an "event study" claim needs a measured study.
3. ``check_release_figures``: a figure written for a release the event calendar read (unemployment, the cash rate decision)
   must be the calendar's.
4. ``quantified_families`` / ``QUANTIFIED_MINIMUM``: a family counts as quantified only with a traced finding that has a figure
   and a date, a scan row, or a reading a data tool took from its source. ``is_empty_finding`` drops "not retrieved" records.
5. ``scenario_depth``: how many scenario probabilities are market, model or judgement, and how many judgement ones carry an outside
   view (a base rate) in their evidence. Advisory.
6. ``view_block``: a block written by code after grounding: the evidence grade of each family, the stored outside view and the
   dated events that would change the view, every figure a stored one.
"""
from __future__ import annotations

import re
from typing import Any

from prophet_agent.runtime.contracts import _check, _ok_result

HEADER = "Driver validity and what would change this view (written by code from the stored reads)"
# After these lines the answer holds code-written blocks whose figures are the ledger's own; claims are read before them.
_CODE_BLOCKS = ("Driver scan (written by code", "What event markets priced", "Accuracy check (computed", HEADER)

CLAIM_SEVERITY = "block"
DEPTH_SEVERITY = "warn"


def _flat(history: Any) -> list[dict]:
    from prophet_agent.runtime.prediction_quality import _flatten
    return _flatten(history)


def prose(answer: str) -> str:
    """The answer up to its first code-written block."""
    cut = len(answer or "")
    for h in _CODE_BLOCKS:
        i = (answer or "").find(h)
        if 0 <= i < cut:
            cut = i
    return (answer or "")[:cut]


# ------------------------------------------------------------------------------------------------- stored reads
def scan_rows(history: Any) -> list[dict]:
    """The newest driver_scan's scored rows: family, id, label and the verdict, as stored."""
    from prophet_agent.runtime import scan_table
    scan = scan_table._scan(history)
    return [d for d in (scan or {}).get("drivers") or [] if isinstance(d, dict) and isinstance(d.get("verdict"), dict)]


def adopted_driver_ids(history: Any) -> list[str]:
    """The ids of the newest driver_scan's drivers it adopted: the only drivers that may move a forecast's centre
    (scenario_forecast's gate). Read from the stored verdicts, so a replayed mission gets the same ids."""
    return sorted({str(r["id"]).strip() for r in scan_rows(history)
                   if str(r.get("id") or "").strip() and (r.get("verdict") or {}).get("decision") == "adopt"})


def risk_rows(history: Any) -> tuple[list[dict], bool]:
    """The newest risk_regime indices (index, month, value, percentile_10y, regime) and whether any event study was measured."""
    for h in reversed(_flat(history)):
        res = _ok_result(h, "risk_regime")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        rows = [r for r in (full.get("indices") or res.get("indices") or []) if isinstance(r, dict) and r.get("index")]
        studies = full.get("event_studies") or res.get("event_studies") or []
        measured = any(isinstance(s, dict) and s.get("measured") for s in studies)
        return rows, measured
    return [], False


def calendar_events(history: Any) -> dict | None:
    """The newest event_calendar read: {"ahead": [...], "recent": [...], "version": ...} with events as dicts."""
    for h in reversed(_flat(history)):
        res = _ok_result(h, "event_calendar")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else None
        src = full if full and isinstance(full.get("ahead"), list) and full["ahead"] and isinstance(full["ahead"][0], dict) else res
        return {"ahead": src.get("ahead") or [], "recent": src.get("recent") or [],
                "version": src.get("calendar_version") or res.get("calendar_version")}
    return None


def _event_line(e: Any) -> str:
    if isinstance(e, str):
        return e
    out = (e.get("outcome") or {}).get("summary") if isinstance(e.get("outcome"), dict) else None
    return f"{e.get('start')} {e.get('title')} [{e.get('date_confidence')}]" + (f": {out}" if out else "")


# ------------------------------------------------------------------------------------ claims about the driver scan
_WIN = re.compile(r"\bwon\b(?!\s*\d)|\bMASE gain\s*(?:of\s*)?[+:]?\s*\+?\d|\bimproved (?:the )?(?:forecast|accuracy|MASE|centre|center)|"
                  r"\bbeat (?:the )?(?:baseline|naive|drift|simple)|\badopted\b|\bcovariate\b", re.I)
_NEG = re.compile(r"\bno\b|\bnot\b|\bnone\b|\bneither\b|\bwithout\b|didn't|\bharmful\b|\bworse\b|\bdropped\b|\bfailed\b|\bnothing\b", re.I)


def _mentions(line: str, rows: list[dict]) -> list[dict]:
    low = line.lower()
    hit = []
    for r in rows:
        rid = str(r.get("id") or "")
        fam = str(r.get("family") or "").replace("_", " ").lower()
        if (rid and re.search(rf"(?<![A-Za-z0-9]){re.escape(rid)}(?![A-Za-z0-9])", line, re.I)) or (fam and fam in low):
            hit.append(r)
    # A series named in the line is the driver meant; its family's other rows are named only when no id was.
    named = [r for r in hit if r.get("id") and re.search(rf"(?<![A-Za-z0-9]){re.escape(str(r['id']))}(?![A-Za-z0-9])", line, re.I)]
    return named or hit


def _verdict_text(rows: list[dict]) -> str:
    parts = []
    for r in rows[:3]:
        v = r["verdict"]
        wins = f", {v.get('wins')}/{v.get('folds')} windows" if isinstance(v.get("wins"), int) else ""
        gain = f"MASE gain {float(v['mase_gain_pct']):+.1f}%" if isinstance(v.get("mase_gain_pct"), (int, float)) else "no gain stored"
        parts.append(f"{r.get('id') or r.get('family')}: {v.get('decision')} ({gain}{wins})")
    return "driver scan, " + "; ".join(parts)


def _false_win_lines(answer: str, history: Any) -> list[tuple[str, list[dict]]]:
    rows = scan_rows(history)
    if not rows:
        return []
    out = []
    for line in prose(answer).splitlines():
        if not _WIN.search(line) or _NEG.search(line):
            continue
        hit = _mentions(line, rows)
        if hit and not any(r["verdict"].get("decision") == "adopt" for r in hit):
            out.append((line, hit))
    return out


def check_driver_test_claims(answer: str, history: Any) -> dict | None:
    """A line that says a driver won or improved the forecast must match an adopted scan row (None without a scan or answer)."""
    if not answer or not scan_rows(history):
        return None
    bad = _false_win_lines(answer, history)
    if not bad:
        return _check("driver_claims_match_scan", True, "no driver is called a winner that the stored scan did not adopt",
                      CLAIM_SEVERITY)
    detail = "; ".join(f"'{line.strip()[:110]}' but the stored {_verdict_text(hit)}" for line, hit in bad[:3])
    return _check("driver_claims_match_scan", False,
                  "the answer says a driver won or improved the forecast where the stored driver scan did not adopt it: " + detail
                  + ". State the stored verdict (tested, no effect on the centre) and keep a driver's channel and direction as "
                  "mechanism, not as a measured gain", CLAIM_SEVERITY)


def fix_driver_test_claims(answer: str, history: Any) -> str:
    """The answer with each false win claim replaced, in its table cell or sentence, by the stored verdict."""
    bad = {line: hit for line, hit in _false_win_lines(answer, history)}
    if not bad:
        return answer
    out = []
    for line in (answer or "").split("\n"):
        hit = bad.get(line)
        if hit is None:
            out.append(line)
            continue
        text = _verdict_text(hit)
        if line.lstrip().startswith("|"):
            cells = line.split("|")
            idx = [i for i, c in enumerate(cells) if _WIN.search(c) and not _NEG.search(c)]
            if not idx:
                idx = [max(i for i, c in enumerate(cells[:-1]) if c.strip())] if any(c.strip() for c in cells[:-1]) else []
            for i in idx:
                cells[i] = f" Tested: {text} "
            out.append("|".join(cells))
        else:
            sents = re.split(r"(?<=[.;])\s+", line)
            keep = [s if not (_WIN.search(s) and not _NEG.search(s)) else f"Tested: {text}." for s in sents]
            out.append(" ".join(dict.fromkeys(keep)))
    return "\n".join(out)


# ---------------------------------------------------------------------------------- claims about GPR and EPU readings
_GPR_LINE = re.compile(r"\bGPR\b|geopolitical risk", re.I)
_EPU_LINE = re.compile(r"\bEPU\b|policy[- ]uncertainty", re.I)
_PCT_ORD = re.compile(r"(\d{1,3})(?:st|nd|rd|th)[- ]percentile", re.I)
_PCT_OF = re.compile(r"(\d{1,3})\s*%\s*of\s+(?:its|the)\s+(?:last\s+)?(?:ten|10)[- ]years?", re.I)
_REGIME = re.compile(r"\b(low|mid|medium|moderate|high|elevated|extreme)[- ](?:risk[- ])?regime\b|"
                     r"\bregime\s*(?:is|was|of|:)?\s*(low|mid|medium|moderate|high|elevated)\b", re.I)
_REGIME_NORM = {"medium": "mid", "moderate": "mid", "elevated": "high", "extreme": "high"}
_EVENT_STUDY = re.compile(r"event[- ]stud(?:y|ies)", re.I)
_STUDY_CLAIM = re.compile(r"\bshows?\b|\bshowed\b|\bfound\b|\bmeasured\b|\bindicates?\b|\bimplies\b|[+\-–]\s*\$?\d", re.I)


def _norm_regime(w: str) -> str:
    w = w.lower()
    return _REGIME_NORM.get(w, w)


def _candidates(line: str, rows: list[dict]) -> list[dict]:
    low = line.lower()
    out: list[dict] = []
    if _GPR_LINE.search(line):
        key = "gpr_threats" if "threat" in low else "gpr_acts" if re.search(r"\bacts\b", low) else None
        out += [r for r in rows if (r["index"] == key if key else str(r["index"]).startswith("gpr"))]
    if _EPU_LINE.search(line):
        key = ("epu_us" if re.search(r"united states|\bus\b|american", low) else "epu_au" if "australia" in low
               else "epu_global" if re.search(r"global|world", low) else None)
        out += [r for r in rows if (r["index"] == key if key else str(r["index"]).startswith("epu"))]
    return out


def _risk_findings(answer: str, history: Any) -> list[dict]:
    rows, measured = risk_rows(history)
    if not rows:
        return []
    found = []
    for line in prose(answer).splitlines():
        if not (_GPR_LINE.search(line) or _EPU_LINE.search(line)):
            continue
        cand = _candidates(line, rows)
        pcts = [float(m.group(1)) for m in _PCT_ORD.finditer(line)] + [float(m.group(1)) for m in _PCT_OF.finditer(line)]
        regimes = [_norm_regime(next(g for g in m.groups() if g)) for m in _REGIME.finditer(line)]
        if cand and (pcts or regimes):
            def agrees(r: dict) -> bool:
                p = r.get("percentile_10y")
                ok_p = (not pcts) or (isinstance(p, (int, float)) and any(abs(x - 100 * p) <= 8 for x in pcts))
                ok_r = (not regimes) or _norm_regime(str(r.get("regime"))) in regimes
                return ok_p and ok_r
            if not any(agrees(r) for r in cand):
                found.append({"kind": "reading", "line": line, "rows": cand[:3]})
        if not measured and _EVENT_STUDY.search(line) and _STUDY_CLAIM.search(line):
            found.append({"kind": "study", "line": line, "rows": []})
    return found


def check_risk_readings(answer: str, history: Any) -> dict | None:
    """A percentile or regime written beside GPR or EPU matches the stored reading, and an event-study claim has a measured study."""
    if not answer or not risk_rows(history)[0]:
        return None
    bad = _risk_findings(answer, history)
    if not bad:
        return _check("risk_readings_match", True, "the answer's GPR and EPU readings match the stored risk_regime", CLAIM_SEVERITY)
    parts = []
    for b in bad[:3]:
        if b["kind"] == "study":
            parts.append(f"'{b['line'].strip()[:100]}' cites an event study, and the stored study is measured: false (it does not "
                         "load historical index vintages)")
        else:
            stored = "; ".join(f"{r['index']} {r.get('value')} in {r.get('month')}, {100 * float(r.get('percentile_10y') or 0):.0f}th "
                               f"percentile, regime {r.get('regime')}" for r in b["rows"])
            parts.append(f"'{b['line'].strip()[:100]}' but stored: {stored}")
    return _check("risk_readings_match", False,
                  "a risk-index reading in the answer differs from the stored risk_regime result: " + " | ".join(parts)
                  + ". Quote the stored percentile and regime, and call a spike response an assumption unless a study measured it",
                  CLAIM_SEVERITY)


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def fix_risk_readings(answer: str, history: Any) -> str:
    """The answer with a wrong percentile and regime beside GPR or EPU replaced by the stored ones, and an unmeasured
    event-study claim replaced by a statement that none was measured."""
    bad: dict[str, list[dict]] = {}
    for b in _risk_findings(answer, history):
        bad.setdefault(b["line"], []).append(b)
    if not bad:
        return answer
    out = []
    for line in (answer or "").split("\n"):
        for b in bad.get(line, []):
            if b["kind"] == "reading" and b["rows"]:
                r = b["rows"][0]
                p = r.get("percentile_10y")
                if isinstance(p, (int, float)):
                    line = _PCT_ORD.sub(lambda m: f"{_ordinal(round(100 * p))} percentile", line)
                    line = _PCT_OF.sub(lambda m: f"{round(100 * p)}% of its last ten years", line)
                line = _REGIME.sub(lambda m: m.group(0).replace(next(g for g in m.groups() if g), str(r.get("regime"))), line)
            elif b["kind"] == "study":
                note = "the index's spike response is an assumption: the stored risk study did not load historical vintages"
                if line.lstrip().startswith("|"):
                    line = "|".join(f" {note} " if _EVENT_STUDY.search(c) else c for c in line.split("|"))
                else:
                    line = " ".join(f"{note}." if _EVENT_STUDY.search(x) else x for x in re.split(r"(?<=[.;])\s+", line))
        out.append(line)
    return "\n".join(out)


# --------------------------------------------------------------------------- figures of releases the calendar has read
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_NOT_A_RELEASE = re.compile(r"\bIMF\b|forecast|projection|\bWEO\b|expected|implied|futures|market pricing|\bpath\b|youth|underemploy|\btrend\b|"
                            r"\bshould\b|\bwould\b|outlook", re.I)
_PERCENT = re.compile(r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s*%")


def _release_facts(history: Any) -> list[dict]:
    cal = calendar_events(history)
    if not cal:
        return []
    facts = []
    for e in cal["recent"]:
        line = _event_line(e)
        m_u = re.search(r"unemployment\s+(\d{1,2}(?:\.\d+)?)\s*%", line, re.I)
        m_c = re.search(r"cash rate[^%]{0,40}?to\s+(\d{1,2}(?:\.\d+)?)\s*%", line, re.I)
        when = re.search(r"\b(" + "|".join(_MONTHS) + r")\s+(20\d\d)\b", line, re.I)
        start = re.match(r"\s*(20\d\d)-(\d\d)", line)
        if m_u and when:
            facts.append({"topic": "unemployment", "value": float(m_u.group(1)), "month": when.group(1).lower(), "year": when.group(2),
                          "tol": 0.06, "source": line[:140]})
        if m_c and start:
            month = _MONTHS[int(start.group(2)) - 1]
            facts.append({"topic": "cash rate", "value": float(m_c.group(1)), "month": month, "year": start.group(1), "tol": 0.011,
                          "source": line[:140]})
    return facts


def _dated_line(line: str, fact: dict) -> bool:
    low = line.lower()
    abbr = fact["month"][:3]
    return fact["year"] in low and bool(re.search(rf"\b(?:{fact['month']}|{abbr})\b", low))


def _release_findings(answer: str, history: Any) -> list[tuple[str, dict, list[float]]]:
    out = []
    facts = _release_facts(history)
    for line in prose(answer).splitlines():
        if _NOT_A_RELEASE.search(line):
            continue
        for f in facts:
            if f["topic"] not in line.lower() or not _dated_line(line, f):
                continue
            figs = [float(x) for x in _PERCENT.findall(line)]
            if figs and not any(abs(x - f["value"]) <= f["tol"] for x in figs):
                out.append((line, f, figs))
    return out


def check_release_figures(answer: str, history: Any) -> dict | None:
    """A figure the answer gives for a release the event calendar read (unemployment, the cash-rate decision) is the release's."""
    if not answer or not _release_facts(history):
        return None
    bad = _release_findings(answer, history)
    if not bad:
        return _check("release_figures_match_calendar", True, "figures for read releases match the event calendar", CLAIM_SEVERITY)
    detail = "; ".join(f"'{line.strip()[:100]}' gives {', '.join(f'{x:g}' for x in figs)} % but the calendar read {f['value']:g} % "
                       f"({f['source']})" for line, f, figs in bad[:3])
    return _check("release_figures_match_calendar", False,
                  "the answer gives a figure for a release that the event calendar read from its official source, and it differs: "
                  + detail + ". Use the calendar's figure, or say which source disagrees and why it is the better read", CLAIM_SEVERITY)


_ATTRIBUTION = re.compile(r"\((?:sub-?agent|researcher|lane)[^)]*\)|\[`(?:sub-?agent|researcher|lane)[^\]]*`\]", re.I)


def fix_release_figures(answer: str, history: Any) -> str:
    """The answer with a release figure that differs from the calendar's replaced by it, and a sub-agent's attribution on that
    line replaced by the calendar's, so the line does not credit the wrong read with the right figure."""
    bad = {line: f for line, f, _figs in _release_findings(answer, history)}
    if not bad:
        return answer
    out = []
    for line in (answer or "").split("\n"):
        f = bad.get(line)
        if f is not None:
            pat = re.compile(rf"({f['topic']}(?: rate| target)?[^0-9%]{{0,40}}?)(\d{{1,2}}(?:\.\d+)?)(\s*%)", re.I)
            m = pat.search(line)
            if m and abs(float(m.group(2)) - f["value"]) > f["tol"]:
                line = line[:m.start(2)] + f"{f['value']:g}" + line[m.end(2):]
                line = _ATTRIBUTION.sub("(event calendar, official release)", line)
        out.append(line)
    return "\n".join(out)


# -------------------------------------------------------------------------------- what counts as a quantified driver
_EMPTY = re.compile(r"not retrieved|not downloaded|not researched|not found|unavailable|not located|not read\b|could not|consent wall|"
                    r"\bblocked\b|inaccessible|no (?:accessible|readable|dated|primary|official|current|usable)\b|\b40[34]\b|"
                    r"not measured|not obtained|was not (?:fetched|read|published)|timed? ?out", re.I)
_FIGURE = re.compile(r"\d")
_DATE = re.compile(r"\b(?:19|20)\d\d\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\bQ[1-4]\b", re.I)


def is_empty_finding(f: dict) -> bool:
    """A record whose signal says it was not retrieved, blocked or unavailable: a gap, not research."""
    return bool(_EMPTY.search(str(f.get("signal") or "")))


def is_quantified_finding(f: dict) -> bool:
    sig = str(f.get("signal") or "")
    return (not is_empty_finding(f)) and bool(_FIGURE.search(sig)) and bool(_DATE.search(sig))


def quantified_families(good: list[dict], scanned: set[str], read: set[str]) -> set[str]:
    """Families with a traced dated figure, a scored scan row, or a reading a data tool took from its source."""
    return {f["family"] for f in good if is_quantified_finding(f)} | set(scanned) | set(read)


def depth_gaps(domain: str, quantified: set[str], researched: list[str]) -> list[str]:
    """What the fundamentals check adds to its missing list: families quantified against the domain's minimum, and one traced
    political or geopolitical driver (a dated figure, not a mention)."""
    from prophet_agent.research import driver_families as dfam
    need = dfam.QUANTIFIED_MINIMUM.get(domain, dfam.QUANTIFIED_MINIMUM["general"])
    out = []
    if len(quantified) < need:
        out.append(f"driver families quantified (a traced reading with a figure and a date, a scan row, or a data tool's reading): "
                   f"{len(quantified)} of {need}; a family recorded as not retrieved is a gap, not a reading")
    if domain != "sports_league" and domain in dfam.DOMAINS:
        keys = {f["key"] for f in dfam.DOMAINS[domain]["families"]}
        pol = [k for k in keys if dfam.dimension_of(k) in ("political", "geopolitical")]
        if pol and not any(dfam.dimension_of(k) in ("political", "geopolitical") for k in quantified):
            out.append("a political or geopolitical driver with a dated figure traced to a call (a risk_regime reading of the "
                       "geopolitical risk or policy-uncertainty index, an event_calendar entry, or a researched figure with its date)")
    return out


# ---------------------------------------------------------------------------------------------------- scenarios
_BASE_RATE = re.compile(r"base rate|reference class|outside view|historical(?:ly)?|since (?:19|20)\d\d|\b\d+ of (?:the last )?\d+\b|"
                        r"\b\d+ out of \d+\b|\d+(?:\.\d+)?\s*%\s*of (?:months|years|meetings|seasons|windows|the time|quarters)|"
                        r"frequency|in the past \d+", re.I)


def scenario_depth(history: Any) -> dict | None:
    """Probability sources and outside views of the newest scenario_forecast call, from its arguments."""
    for h in reversed(_flat(history)):
        if _ok_result(h, "scenario_forecast") is None or not isinstance(h.get("args"), dict):
            continue
        scen = [s for s in h["args"].get("scenarios") or [] if isinstance(s, dict)]
        if not scen:
            continue
        src = {"market": 0, "model": 0, "judgement": 0}
        no_base = []
        for s in scen:
            k = str(s.get("probability_source") or "judgement").lower()
            src[k if k in src else "judgement"] += 1
            if k not in ("market", "model") and not _BASE_RATE.search(f"{s.get('why') or ''} {s.get('evidence') or ''}"):
                no_base.append(str(s.get("name") or "?")[:40])
        return {"n": len(scen), "sources": src, "judgement_without_base_rate": no_base,
                "judgement_weight": round(sum(float(s.get("probability") or 0) for s in scen
                                              if str(s.get("probability_source") or "judgement").lower() == "judgement"), 3)}
    return None


def check_scenario_depth(history: Any) -> dict | None:
    """Advisory: judgement-probability scenarios should state an outside view (a base rate) before the inside-view adjustment."""
    d = scenario_depth(history)
    if not d:
        return None
    lacking = d["judgement_without_base_rate"]
    if not lacking:
        return _check("scenario_depth", True, f"{d['n']} scenarios, every judgement probability states an outside view", DEPTH_SEVERITY)
    return _check("scenario_depth", False,
                  f"{len(lacking)} of {d['n']} scenario probabilities are judgement with no outside view in their evidence "
                  f"({'; '.join(lacking[:4])}). Give the reference-class frequency first (for example how often it happened in "
                  "the history read), then say why this case differs", DEPTH_SEVERITY)


# ---------------------------------------------------------------------------------------------------- the block
def _grade(family: str, rows: list[dict], kinds_tested: set[str]) -> tuple[str, str]:
    mine = [r for r in rows if str(r.get("family")) == family]
    if mine:
        if any(r["verdict"].get("decision") == "adopt" for r in mine):
            return "adopted by the held-out scan", _verdict_text([r for r in mine if r["verdict"].get("decision") == "adopt"])
        harm = all(r["verdict"].get("decision") == "harmful" for r in mine)
        return ("tested: harmful" if harm else "tested: no effect on the centre"), _verdict_text(mine)
    if family in kinds_tested:
        return "tested by a call in the mission", ""
    return "", ""


def view_block(history: Any, goal: str = "") -> str:
    """The grade table, outside view and dated triggers, or "" when the mission holds none of them."""
    from prophet_agent.research import driver_families as dfam
    rows = scan_rows(history)
    risks, _measured = risk_rows(history)
    cal = calendar_events(history)
    depth = scenario_depth(history)
    lines: list[str] = []
    table: list[str] = []
    seen: set[str] = set()
    for r in rows:
        fam = str(r.get("family") or "")
        if fam in seen:
            continue
        seen.add(fam)
        grade, stored = _grade(fam, rows, set())
        table.append(f"| {fam.replace('_', ' ')} | {dfam.dimension_of(fam)} | {grade} | {stored} |")
    for r in risks:
        idx = str(r["index"])
        if idx not in ("gpr", "epu_us", "epu_au", "epu_global") or not r.get("month"):
            continue
        p = r.get("percentile_10y")
        table.append(f"| {r.get('label') or idx} | {'geopolitical' if idx == 'gpr' else 'political'} | read from its source, "
                     f"not tested against the target | {r.get('value')} in {r.get('month')}"
                     + (f", {_ordinal(round(100 * p))} percentile of ten years" if isinstance(p, (int, float)) else "")
                     + f", regime {r.get('regime')} |")
    if table:
        lines += ["| Driver family or index | Dimension | Evidence grade | Stored result |", "|---|---|---|---|"] + table
    for h in reversed(_flat(history)):
        res = _ok_result(h, "recession_probability")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        models = full.get("models") if isinstance(full.get("models"), dict) else {}
        m = models.get(full.get("model")) if full.get("model") else None
        if isinstance(m, dict) and isinstance(m.get("base_rate"), (int, float)) and m.get("recessions_in_labels") is not None:
            lines += ["", f"Outside view: a US recession began within 12 months of {m.get('recessions_in_labels')} of "
                          f"{m.get('labels_used')} labelled months ({100 * float(m['base_rate']):.1f}%); the {full.get('model')} model's "
                          f"reading now is {100 * float(m.get('probability') or 0):.1f}%"
                          + ("" if m.get("usable") else " (not used: it did not beat the base rate on past origins)") + "."]
        break
    if depth:
        s = depth["sources"]
        lines += ["", f"Scenario probabilities: {s['market']} read from a market, {s['model']} from a model, {s['judgement']} judgement "
                      f"(judgement weight {100 * depth['judgement_weight']:.0f}%)."]
    if cal and (cal["ahead"] or cal["recent"]):
        lines += ["", f"Dated events that would change this view (event calendar {cal.get('version')}; a date's label says how it was read):"]
        lines += [f"- {_event_line(e)}" for e in cal["ahead"][:6]]
        if cal["recent"]:
            lines += ["Latest outcomes read:"] + [f"- {_event_line(e)}" for e in cal["recent"][:3]]
    if not lines:
        return ""
    return HEADER + ":\n\n" + "\n".join(lines)
