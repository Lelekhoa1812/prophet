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
4. ``is_empty_finding`` drops "not retrieved" records. How many drivers an answer needs is the evaluator's judgement against the
   research plan (owner decision, 2026-12-22); nothing here counts them.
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


def _verdict_text(rows: list[dict], scored: int | None = None) -> str:
    if not rows:
        # A claim that names no scored driver, made when the scan adopted none: the scan's own verdict is that none was adopted.
        return (f"driver scan: none of its {scored} drivers was adopted (none improved the forecast on the corrected test, so "
                "no driver moved the centre)" if scored else "driver scan: no driver was adopted")
    parts = []
    for r in rows[:3]:
        v = r["verdict"]
        wins = f", {v.get('wins')}/{v.get('folds')} windows" if isinstance(v.get("wins"), int) else ""
        gain = f"MASE gain {float(v['mase_gain_pct']):+.1f}%" if isinstance(v.get("mase_gain_pct"), (int, float)) else "no gain stored"
        parts.append(f"{r.get('id') or r.get('family')}: {v.get('decision')} ({gain}{wins})")
    return "driver scan, " + "; ".join(parts)


# Round 20261209-072935 (AURATE 05825a67, done_verified): "Driver scan tested 10 families; two were adopted as covariates (trimmed-mean
# inflation, commodities/energy terms-of-trade signal). The rest were researched but not adopted as measured drivers." passed although
# the scan adopted none: the "not" of the second sentence excused the whole line. Claims are read one sentence at a time. A claim of
# adoption that names no scored driver is false when the scan adopted none.
_ADOPT_CLAIM = re.compile(r"\badopted\b|\bimproved (?:the )?(?:forecast|accuracy|MASE|centre|center)|\bkept as (?:a )?covariates?\b|"
                          r"\bmoved the cent(?:re|er)\b", re.I)
# A sentence about the forecast combination or its centre says a forecast was adopted, not a driver. It is skipped only when it
# names no scored driver: a sentence that names one is still checked against that driver's verdict. Waiver review 2026-12-16:
# 22 of the 74 flagged lines on the seeded missions were this case.
_FORECAST_LEVEL = re.compile(r"\b(?:combination|centre|center)\b", re.I)


def _row_hit(row: str, rows: list[dict]) -> list[dict]:
    """The scored drivers a table row is about: those named in its leading cells (dimension, driver, reading). The same round:
    the commodities row's channel cell said "upside inflation risk", and the inflation driver's verdict was written into the
    commodities row. A family named in a later cell (the channel, the effect) is not the row's driver."""
    cells = [c for c in row.strip().strip("|").split("|") if c.strip()]
    for cell in cells[:3]:
        if _WIN.search(cell) and not _mentions(cell, rows):
            break                                     # the claim cell: what follows describes, it does not name
        hit = _mentions(cell, rows)
        if hit:
            return hit
    return []


def _false_win_lines(answer: str, history: Any) -> list[tuple[str, list[dict]]]:
    rows = scan_rows(history)
    if not rows:
        return []
    none_adopted = not any(r["verdict"].get("decision") == "adopt" for r in rows)
    out = []
    for line in prose(answer).splitlines():
        table = line.lstrip().startswith("|")
        units = [line] if table else re.split(r"(?<=[.;])\s+", line)
        for unit in units:
            if not _WIN.search(unit) or _NEG.search(unit):
                continue
            hit = _row_hit(unit, rows) if table else _mentions(unit, rows)
            if hit and not any(r["verdict"].get("decision") == "adopt" for r in hit):
                out.append((line, hit))
                break
            if not hit and _FORECAST_LEVEL.search(unit):
                continue                                  # the adoption is of the combination or its centre, not of a driver
            if not hit and none_adopted and _ADOPT_CLAIM.search(unit):
                out.append((line, []))
                break
    return out


def check_driver_test_claims(answer: str, history: Any) -> dict | None:
    """A line that says a driver won or improved the forecast must match an adopted scan row (None without a scan or answer)."""
    if not answer or not scan_rows(history):
        return None
    bad = _false_win_lines(answer, history)
    if not bad:
        return _check("driver_claims_match_scan", True, "no driver is called a winner that the stored scan did not adopt",
                      CLAIM_SEVERITY)
    scored = len(scan_rows(history))
    detail = "; ".join(f"'{line.strip()[:110]}' but the stored {_verdict_text(hit, scored)}" for line, hit in bad[:3])
    return _check("driver_claims_match_scan", False,
                  "the answer says a driver won or improved the forecast where the stored driver scan did not adopt it: " + detail
                  + ". State the stored verdict (tested, no effect on the centre) and keep a driver's channel and direction as "
                  "mechanism, not as a measured gain", CLAIM_SEVERITY)


def fix_driver_test_claims(answer: str, history: Any) -> str:
    """The answer with each false win claim replaced, in its table cell or sentence, by the stored verdict."""
    bad = {line: hit for line, hit in _false_win_lines(answer, history)}
    if not bad:
        return answer
    scored = len(scan_rows(history))
    none_adopted = not adopted_driver_ids(history) and not any(r["verdict"].get("decision") == "adopt" for r in scan_rows(history))
    out = []
    for line in (answer or "").split("\n"):
        hit = bad.get(line)
        if hit is None:
            out.append(line)
            continue
        text = _verdict_text(hit, scored)
        if line.lstrip().startswith("|"):
            cells = line.split("|")
            idx = [i for i, c in enumerate(cells) if _WIN.search(c) and not _NEG.search(c)]
            if not idx:
                idx = [max(i for i, c in enumerate(cells[:-1]) if c.strip())] if any(c.strip() for c in cells[:-1]) else []
            for i in idx:
                cells[i] = f" Tested: {text} "
            out.append("|".join(cells))
        elif none_adopted:
            # The scan adopted no driver: the line's account of which were adopted is replaced whole, so no "the rest were not"
            # is left pointing at a claim that was taken out.
            lead = re.match(r"^\s*(?:[-*\u2022]\s+|\d+\.\s+)?", line).group(0)
            named = f" ({text.removeprefix('driver scan, ')})" if hit else ""
            out.append(f"{lead}Driver scan: {scored} drivers were scored against the target and none was adopted, because none "
                       f"improved the forecast on the corrected test{named}; no driver moved the centre.")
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
        # "GPR acts" names its sub-index; a "threats" or "acts" elsewhere on the line is only a fallback.
        named = set(re.findall(r"\bgpr[- ](acts|threats)\b", low))
        key = (f"gpr_{named.pop()}" if len(named) == 1
               else "gpr_threats" if "threat" in low else "gpr_acts" if re.search(r"\bacts\b", low) else None)
        out += [r for r in rows if (r["index"] == key if key else str(r["index"]).startswith("gpr"))]
    if _EPU_LINE.search(line):
        key = ("epu_us" if re.search(r"united states|\bus\b|american", low) else "epu_au" if "australia" in low
               else "epu_global" if re.search(r"global|world", low) else None)
        out += [r for r in rows if (r["index"] == key if key else str(r["index"]).startswith("epu"))]
    return out


# One risk index named on a line, with the qualifier that comes before it.
_RISK_MENTION = re.compile(r"(?:\b(?:global|world|US|U\.S\.|American|Australian|United States)\s+)?"
                           r"(?:\bGPR\b(?:[- ](?:acts|threats))?|\bEPU\b|geopolitical risk|policy[- ]uncertainty)", re.I)


def _stated(text: str) -> tuple[list[float], list[str]]:
    """The percentiles and regimes a piece of a line states."""
    pcts = [float(m.group(1)) for m in _PCT_ORD.finditer(text)] + [float(m.group(1)) for m in _PCT_OF.finditer(text)]
    return pcts, [_norm_regime(next(g for g in m.groups() if g)) for m in _REGIME.finditer(text)]


def _agrees(row: dict, pcts: list[float], regimes: list[str]) -> bool:
    p = row.get("percentile_10y")
    ok_p = (not pcts) or (isinstance(p, (int, float)) and any(abs(x - 100 * p) <= 8 for x in pcts))
    return ok_p and ((not regimes) or _norm_regime(str(row.get("regime"))) in regimes)


def _each_index_agrees(line: str, rows: list[dict]) -> bool:
    """For a line naming several indices: each index's own stretch of the line agrees with its stored reading.

    Round 20261215-153233 (GOLD): "GPR 119 (59th percentile, mid regime), GPR-acts 113 (69th, high), ..." was read as one
    statement about GPR-acts. Asked only after the whole line disagrees, so it can clear a finding and never adds one."""
    mentions = list(_RISK_MENTION.finditer(line))
    if len(mentions) < 2:
        return False
    cuts = [0, *(m.start() for m in mentions[1:]), len(line)]
    compared = False
    for start, end in zip(cuts, cuts[1:]):
        part = line[start:end]
        cand = _candidates(part, rows)
        if not re.search(r"\b(?:acts|threats)\b", part, re.I):
            cand = [r for r in cand if r["index"] == "gpr"] or cand          # plain "GPR" is the headline index
        pcts, regimes = _stated(part)
        if cand and (pcts or regimes):
            compared = True
            if not any(_agrees(r, pcts, regimes) for r in cand):
                return False
    return compared


def _risk_findings(answer: str, history: Any) -> list[dict]:
    rows, measured = risk_rows(history)
    if not rows:
        return []
    found = []
    for line in prose(answer).splitlines():
        if not (_GPR_LINE.search(line) or _EPU_LINE.search(line)):
            continue
        cand = _candidates(line, rows)
        pcts, regimes = _stated(line)
        if cand and (pcts or regimes):
            if not any(_agrees(r, pcts, regimes) for r in cand) and not _each_index_agrees(line, rows):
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


# Round 20261211-015003 (AURATE): "436 monthly observations of the RBA cash rate target (FIRMMCRT) from August 1990 to November
# 2026, latest 4.83% on 2026-11-30 [`out/series.json > series > value`]" was refused against the 4.85% decision, and the fixer
# would have written 4.85 into a line about the series' last value. A figure traced to a file the run read is a reading of that
# data (the figure check covers it), and the answer had also said, on its own line, that the series and the calendar differ.
_DATA_TRACE = re.compile(r"`(?:out|in)/[^`]+`")
_EXPLAINS = re.compile(r"calendar|disagree|discrepanc|differ|whereas|\bwhile\b|instead|versus|\bvs\b|monthly average", re.I)


def _explained(lines: list[str], f: dict, figs: list[float]) -> bool:
    """Another line names both the calendar's figure and the one given, and says they differ: what the check asks for."""
    for line in lines:
        nums = [float(x) for x in _PERCENT.findall(line)]
        if (_EXPLAINS.search(line) and any(abs(x - f["value"]) <= f["tol"] for x in nums)
                and any(abs(x - y) < 1e-9 for x in nums for y in figs)):
            return True
    return False


TOPIC_BEFORE = 80   # characters a release's name may come before its figure ("cash rate target was raised to 4.85%")
TOPIC_AFTER = 15    # and after it ("4.60% cash rate")


# Round 20261213-095052 (AURATE): "0.25-0.5 pp trimmed-mean inflation per 10% ToT rise; cash rate ≈1.5× inflation gap" was refused
# against the 4.85% decision: "cash rate" came 20 characters after "10%", past the clause break, and the row was rewritten in
# about 20 steps. A figure is the topic's when the topic follows it inside the same clause, and "per 10%" is a rate's base.
_CLAUSE_BREAK = re.compile(r"[;,.:|()\[\]]|\b(?:and|but|while|whereas|then)\b")
_RATE_BASE = re.compile(r"\bper\s*$")


def _topic_figures(line: str, topic: str) -> list[float]:
    """The percentages in a line that are figures of the topic: its name comes up to TOPIC_BEFORE characters before the figure,
    with no other percentage between them, or right after it.

    Round 20261211-100140 (AURATE): "| Economic | Trimmed-mean inflation (y/y) | 3.5% (RBA SMP Nov 2026) | Higher inflation ->
    higher cash rate |" was refused against the 4.85% cash-rate decision: the row named the cash rate as the effect of inflation,
    and the check read every percentage in a line that named the topic anywhere."""
    low = line.lower()
    out = []
    for m in _PERCENT.finditer(line):
        before = low[max(0, m.start() - TOPIC_BEFORE):m.start()]
        at = before.rfind(topic)
        near_before = at != -1 and not _PERCENT.search(before[at:])
        after = low[m.end():m.end() + TOPIC_AFTER + len(topic)]
        near_after = topic in after and not _CLAUSE_BREAK.search(after[:after.find(topic)])
        if _RATE_BASE.search(low[max(0, m.start() - 6):m.start()]):
            continue
        if near_before or near_after:
            out.append(float(m.group(1)))
    return out


def _release_findings(answer: str, history: Any) -> list[tuple[str, dict, list[float]]]:
    out = []
    facts = _release_facts(history)
    lines = prose(answer).splitlines()
    for line in lines:
        if _NOT_A_RELEASE.search(line) or _DATA_TRACE.search(line):
            continue
        for f in facts:
            if f["topic"] not in line.lower() or not _dated_line(line, f):
                continue
            figs = _topic_figures(line, f["topic"])
            if figs and not any(abs(x - f["value"]) <= f["tol"] for x in figs) and not _explained(lines, f, figs):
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


# ---------------------------------------------------------------------------------------------------- transmission
# Mission 20 (round 20261209-072935, live on 2664800): 6 of 113 recorded findings carried a magnitude, none a lag, none
# counter-evidence. A driver that names a direction and a channel but no size, no timing and nothing against it cannot be weighed
# against the others, and the reader cannot tell a strong push from a footnote.
_UNIT = re.compile(r"\bbp\b|basis points?|\bpp\b|percentage points?|%|per ?cent|\$|\bUSD\b|elasticit\w*|coefficient|\bbeta\b|"
                   r"points?\b|tonnes?|\bt\b|\bx\b|times\b|sigma|standard deviations?|goals?\b|\bxg\b|per match\b", re.I)
_TIMING = re.compile(r"\b(?:within|after|over|lag\w*|lead\w*|months?|quarters?|years?|weeks?|days?|immediate\w*|"
                     r"by (?:19|20)\d\d|next \w+|meetings?|seasons?|matchdays?)\b", re.I)
_YEAR = re.compile(r"^(?:19|20)\d\d$")


def _size_text(f: dict) -> str:
    """The size the record gives in its magnitude field. A figure in the effect is not read as the size: live records put a
    threshold or a past move there ("clubs over 85% face penalties"), which says nothing of how far the driver pushes the target."""
    return str(f.get("magnitude") or "")


def sized(f: dict, texts: list[str], history: Any = None) -> bool:
    """A finding whose push is sized and timed: a figure with its unit or basis, a lag or timing, and a figure of the size that
    the call holding its evidence printed (so a size from memory does not count). A call the evidence cites by step
    ("simulate_season step 7") holds it too, as the finding trace already reads it.

    Round 20261212-033325 (EPL ca923a4c): the lead cited "simulate_season step 7" for every tested family; this read text only,
    so a size printed by that step could not count, and the run ended partial on driver_transmission."""
    from prophet_agent.runtime.prediction_quality import _call_text, _cited_calls, _traced
    if _is_level(f):
        return False            # a current observed value of the driver is not how far it pushes the target
    size = _size_text(f)
    nums = [n for n in re.findall(r"\d+(?:\.\d+)?", size) if not _YEAR.match(n) and n not in ("0", "1")]
    if not nums or not _UNIT.search(size) or not (f.get("lag") or _TIMING.search(size)):
        return False
    evidence = str(f.get("evidence") or "")
    held = [t for t in texts if _traced(evidence, [t])] + [_call_text(c) for c in _cited_calls(evidence, history)]
    return any(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", t) for n in nums for t in held)


def _is_level(f: dict) -> bool:
    """A magnitude the planner marked as a current observed level (magnitude_kind 'level'), not the push on the target."""
    return str(f.get("magnitude_kind") or "").strip().lower() == "level"


def _size_numbers(f: dict) -> list[str]:
    return [n for n in re.findall(r"\d+(?:\.\d+)?", _size_text(f)) if not _YEAR.match(n) and n not in ("0", "1")]


def countered(f: dict) -> bool:
    return len(str(f.get("counter") or "").strip()) >= 15


def transmission(history: Any, goal: str = "") -> dict | None:
    """The traced findings that are sized and timed, and those with counter-evidence."""
    from prophet_agent.runtime.prediction_quality import driver_state
    st = driver_state(history, goal)
    good = [f for f in st["good"] if not is_empty_finding(f)]
    if not good:
        return None
    size_ok = [f for f in good if sized(f, st["texts"], history)]
    counter_ok = [f for f in good if countered(f)]
    return {"domain": st["domain"], "findings": len(good), "sized": size_ok, "countered": counter_ok,
            "families_sized": sorted({f["family"] for f in size_ok}),
            "families_countered": sorted({f["family"] for f in counter_ok}),
            "untraced_sizes": [f["family"] for f in good if _size_text(f) and not sized(f, st["texts"], history)],
            "untraced_detail": [{"family": f["family"], "numbers": _size_numbers(f)[:4],
                                 "evidence": str(f.get("evidence") or "")[:90], "size": _size_text(f)[:80]}
                                for f in good if _size_text(f) and not sized(f, st["texts"], history)]}


def _cell(text: Any, n: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "/").strip()[:n]


_GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u2009\u202f]\d{3})+(?!\d)")


def _joined(value: Any) -> Any:
    """``value`` with thousands written with spaces ("1 234") closed up, so both spellings read as one figure."""
    if isinstance(value, str):
        return _GROUPED.sub(lambda m: re.sub(r"\D", "", m.group(0)), value)
    if isinstance(value, dict):
        return {k: _joined(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_joined(v) for v in value]
    return value


class _Reader:
    """Which figures of some rows a set of records does not print, reading each record once.

    Motivation: the figure check rebuilds its index of the records on every call, so checking row by row took 87 seconds for
    one large run's driver table. Logic: each record is checked once against every row's text; a figure is missing from a set
    of records when each of them lacks it."""

    def __init__(self, texts: list[str], goal: str):
        self.text, self.goal, self.lacks = "\n".join(texts), goal, {}

    def left(self, figures: list[str], records: list) -> list[str]:
        """The figures that none of ``records`` prints."""
        from prophet_agent.runtime import grounding
        left = list(figures)
        for record in records:
            if not left:
                break
            if id(record) not in self.lacks:
                self.lacks[id(record)] = set(grounding.unverified(self.text, [_joined(record)], self.goal, None))
            left = [x for x in left if x in self.lacks[id(record)]]
        return left


def _missing(rows: list[tuple[str, str]], state: dict, history: Any, goal: str) -> tuple[_Reader, list[list[str]]]:
    """For each (text, evidence) row, the figures the calls behind its evidence do not print; [] when no call is found."""
    from prophet_agent.runtime import grounding
    from prophet_agent.runtime.prediction_quality import _cited_calls, _traced
    texts = [_joined(t) for t, _ in rows]
    cited = [[h for h, printed in zip(state["calls"], state["texts"]) if _traced(e, [printed])] + _cited_calls(e, history)
             if t else [] for t, e in rows]
    wanted = [grounding.unverified(t, [], goal, None) if c else [] for t, c in zip(texts, cited)]
    # A row with a judged figure is read on its own: in the joined text its sentence would excuse that figure in every row.
    judged = [bool(w) and bool(grounding.judged_figures(t)) for t, w in zip(texts, wanted)]
    reader = _Reader([t for t, w, j in zip(texts, wanted, judged) if w and not j], goal)
    return reader, [(_Reader([t], goal) if j else reader).left(w, c) for t, w, c, j in zip(texts, wanted, cited, judged)]


def _judged_nowhere(rows: list[tuple[str, str]], missing: list[list[str]], state: dict, goal: str) -> set[str]:
    """The same question for the rows read on their own, whose text the shared reader does not hold."""
    from prophet_agent.runtime import grounding
    found: set[str] = set()
    for (text, _), m in zip(rows, missing):
        if m and grounding.judged_figures(_joined(text)):
            found |= set(_Reader([_joined(text)], goal).left(m, state["calls"]))
    return found


def cited_unfound(text: str, evidence: str, state: dict, history: Any, goal: str) -> list[str]:
    """The figures of ``text`` that the calls behind a row's evidence do not print.

    Corpus review 2026-12-31: rows stated a Fed funds rate and a borrowing cut their sources did not, and only the source
    itself was ever checked. A mark, never a refusal."""
    return _missing([(text, evidence)], state, history, goal)[1][0]


def unfound_figures(rows: list[tuple[str, str]], state: dict, history: Any, goal: str) -> list[tuple[list[str], list[str]]]:
    """For each (text, evidence) row: the figures its cited calls do not print, and those of them no call of the run prints.

    Saved runs, 31 December 2026: 29% of sized rows named a figure the cited source lacks, and about 98 in 100 of those
    figures were printed elsewhere in the run, so the two are worded apart (owner decision)."""
    reader, missing = _missing(rows, state, history, goal)
    nowhere = set(reader.left(list(dict.fromkeys(x for m in missing for x in m)), state["calls"]))
    nowhere |= _judged_nowhere(rows, missing, state, goal)
    return [(m, [x for x in m if x in nowhere]) for m in missing]


def unfound_note(unfound: list[str], not_in_run: list[str]) -> str:
    """The mark's words, without brackets; "" when every figure is in the cited source."""
    elsewhere = [x for x in unfound if x not in not_in_run]
    parts = []
    if elsewhere:
        parts.append(f"not in the cited source: {', '.join(elsewhere)}")
    if not_in_run:
        parts.append(f"not found in this run: {', '.join(not_in_run)}")
    return "; ".join(parts)


_CITATION_ROWS = 8      # findings named in the note; the count of the rest is stated
_CITATION_CHARS = 1200


def citation_note(args: Any, history: Any, goal: str = "") -> str | None:
    """What a driver record's cited sources do not print, for the planner that just wrote it. None when there is nothing.

    Saved runs, 31 December 2026: 29% of sized rows named such a figure and the model was never told, so the answer's table
    could only mark them. A fact only: the record stands and nothing is ordered."""
    from prophet_agent.runtime.prediction_quality import driver_state
    from prophet_agent.tools.fundamentals_tool import _findings, stored_map_args
    mapped = stored_map_args(args) if isinstance(args, dict) else None
    if not mapped or mapped.get("action") != "record" or not isinstance(mapped.get("findings"), list):
        return None
    try:
        findings = _findings(mapped["findings"], [])
    except ValueError:
        return None
    if not findings:
        return None
    rows = [(" ".join(x for x in (str(f.get("signal") or ""), _size_text(f)) if x), str(f.get("evidence") or ""))
            for f in findings]
    missing = _missing(rows, driver_state(history, goal), history, goal)[1]
    lacking = [f"{f['family']}: {', '.join(m)} (cited: {_cell(e, 80)})" for f, (_, e), m in zip(findings, rows, missing) if m]
    if not lacking:
        return None
    tail = ". A later record of the same family and signal replaces the earlier one."
    head = "recorded. The cited source does not print these figures, so the answer's driver table marks them: "
    shown = lacking[:_CITATION_ROWS]
    while True:      # whole findings only, so the closing sentence is never cut
        more = f"; and {len(lacking) - len(shown)} more findings" if len(lacking) > len(shown) else ""
        note = head + "; ".join(shown) + more + tail
        if len(note) <= _CITATION_CHARS or len(shown) == 1:
            return note[:_CITATION_CHARS]
        shown = shown[:-1]


def _display_size(f: dict, sized_ok: bool) -> str:
    """The size cell: a traced magnitude, else the stored reason or size text, else that no source sized it."""
    if _is_level(f) and _size_text(f):
        return _cell("current level, not an effect: " + _size_text(f), 90)
    if sized_ok and _size_text(f):
        return _cell(_size_text(f), 90)
    size = f.get("size")
    if isinstance(size, dict):
        reason = size.get("reason") or size.get("text") or ""
        if reason:
            return _cell(reason, 90)
        if size.get("sized") is False:
            return "not sized from a source"
    if isinstance(size, str) and size.strip():
        return _cell(size, 90)
    if _size_text(f):
        return _cell(_size_text(f), 90)
    return "not sized from a source"


# Rows printed in the answer's transmission table. A driver map of a real question holds up to about 30 traced findings;
# the table shows them all, and a line says how many it could not show.
TRANSMISSION_ROW_CAP = 40


def transmission_table(history: Any, goal: str = "") -> list[str]:
    """Rows of the traced findings, every cell a stored field. An unsized finding still appears, with why it is not sized."""
    t = transmission(history, goal)
    if t is None:
        return []
    from prophet_agent.research import driver_families as dfam
    from prophet_agent.runtime.prediction_quality import driver_state
    st = driver_state(history, goal)
    good = [f for f in st["good"] if not is_empty_finding(f)]
    sized_ids = {id(f) for f in t["sized"]}
    rows, seen = [], set()
    ordered = t["sized"] + [f for f in t["countered"] if f not in t["sized"]] + [
        f for f in good if f not in t["sized"] and f not in t["countered"]]
    cells = [_display_size(f, id(f) in sized_ids or f in t["sized"]) for f in ordered]
    # Only a cell that shows the magnitude, not a stored reason, is checked against the source.
    marks = unfound_figures([(_size_text(f) if _size_text(f) and _cell(_size_text(f), 40) in c else "",
                              str(f.get("evidence") or "")) for f, c in zip(ordered, cells)], st, history, goal)
    for f, size, mark in zip(ordered, cells, marks):
        key = (f["family"], f["signal"])
        if key in seen:
            continue
        seen.add(key)
        route = f.get("route")
        if isinstance(route, list):
            route = " -> ".join(str(x) for x in route if x)
        if note := unfound_note(*mark):
            size += f" ({note})"
        rows.append(f"| {f['family'].replace('_', ' ')} | {f.get('lens') or dfam.dimension_of(f['family'])} | "
                    f"{_cell(route, 80) or '-'} | {f['direction']} | {size} | "
                    f"{_cell(f.get('lag'), 50) or '-'} | {_cell(f.get('counter'), 110) or '-'} | {_cell(f['evidence'], 60)} |")
    if not rows:
        return []
    shown = rows[:TRANSMISSION_ROW_CAP]
    more = len(rows) - len(shown)
    tail = [f"| {more} more traced rows | | | | | | | the driver map holds them |"] if more > 0 else []
    return ["", "How the main drivers act on the target (from the driver records; a size counts only when the page cited prints it):",
            "", "| Family | Dimension | Route | Push | Size and basis | Timing | Evidence against | Source |",
            "|---|---|---|---|---|---|---|---|"] + shown + tail


# ---------------------------------------------------------------------------------------------------- the driver table
# Round 20261209-093233 (EPL 6992a2ab, done_verified): the "Drivers by dimension" table held "Xabi Alonso pressure ... Not a PL club
# but signals tactical trend; no direct PL impact" and "Coaching background link ... Shared philosophy may affect tactical
# approaches | none", rows that say they do not act on the target, and "| Management| Management | Manager changes |", a row with one
# cell more than its header. A row that says it has no effect is padding, not a driver: it is left out and named in one line.
_NO_EFFECT = re.compile(r"\bno (?:direct |material |measurable )?(?:\w+ )?(?:impact|effect|bearing)\b(?! on (?:the )?(?:\w+ )?"
                        r"(?:range|band|uncertainty))|\bnot an? (?:PL|EPL|Premier League|league|\w+ League) (?:club|team|side)\b|"
                        r"\bdoes not (?:affect|act on|move) the (?:target|forecast|title race|outcome)\b", re.I)


def _cells(row: str) -> list[str]:
    return row.strip().strip("|").split("|")


def tidy_driver_tables(answer: str) -> str:
    """The answer with padding rows left out of its driver tables and a duplicated cell merged where a row has one cell more
    than its header. Only tables whose header names a driver and a channel or direction are touched; code-written blocks are not."""
    if not answer:
        return answer
    body, tail = answer, ""
    cut = len(answer)
    for h in _CODE_BLOCKS:
        i = answer.find(h)
        if 0 <= i < cut:
            cut = i
    body, tail = answer[:cut], answer[cut:]
    lines = body.split("\n")
    out: list[str] = []
    header_n = 0
    in_table = False
    dropped: list[str] = []
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            if in_table and dropped:
                out.append("")
                out.append("_Left out of the driver table because the row's own verdict says it has no bearing on the target: "
                           + "; ".join(dropped[:6]) + "._")
                dropped = []
            in_table = False
            out.append(line)
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if not in_table and re.match(r"^\s*\|[\s:|-]+\|\s*$", nxt):
            in_table = bool(re.search(r"\bdriver\b", line, re.I) and re.search(r"\bchannel\b|\bdirection\b", line, re.I))
            header_n = len(_cells(line))
            out.append(line)
            continue
        if not in_table or re.match(r"^\s*\|[\s:|-]+\|\s*$", line):
            out.append(line)
            continue
        cells = _cells(line)
        if len(cells) == header_n + 1:
            dup = next((k for k in range(len(cells) - 1) if cells[k].strip() and cells[k].strip() == cells[k + 1].strip()), None)
            if dup is not None:
                cells = cells[:dup] + cells[dup + 1:]
                line = "|" + "|".join(cells) + "|"
        if _NO_EFFECT.search(line):
            named = next((c.strip() for c in cells[1:3] if c.strip()), cells[0].strip())
            dropped.append(named[:60])
            continue
        out.append(line)
    if in_table and dropped:
        out += ["", "_Left out of the driver table because the row's own verdict says it has no bearing on the target: "
                + "; ".join(dropped[:6]) + "._"]
    return "\n".join(out) + tail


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
        # Headline GPR and EPU, plus the stored GPR parts and country indices the dashboard already reads.
        if not (idx.startswith("gpr") or idx.startswith("epu")) or not r.get("month"):
            continue
        p = r.get("percentile_10y")
        table.append(f"| {r.get('label') or idx} | {'geopolitical' if idx.startswith('gpr') else 'political'} | read from its source, "
                     f"not tested against the target | {r.get('value')} in {r.get('month')}"
                     + (f", {_ordinal(round(100 * p))} percentile of ten years" if isinstance(p, (int, float)) else "")
                     + f", regime {r.get('regime')} |")
    if table:
        lines += ["| Driver family or index | Dimension | Evidence grade | Stored result |", "|---|---|---|---|"] + table
    try:
        lines += transmission_table(history, goal)
    except Exception:                  # noqa: BLE001 - a view block must not break a finish
        pass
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
