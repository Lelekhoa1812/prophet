"""Two advisory notes on a written answer: a year's total reported for a shorter period, and a web address the run never read.

Motivation vs Logic
Motivation (owner, 2026-12-31): a run reported an annual net-migration total as "people per quarter", and nothing checks that a
linked address was ever read. Logic: both compare the answer with what the tools returned. Each is advice for the model, never
a block: the words around a figure are read by rule and can be wrong.
"""
from __future__ import annotations

import html
import re
from typing import Any

from prophet_agent.runtime import grounding

SAME_WITHIN = 0.005         # a figure within 0.5% of a source's figure is taken to be that figure, restated
SMALLEST_AMOUNT = 1000      # amounts only: a rate or a small count reads the same over several periods

_AMOUNT = r"\d{1,3}(?:,\d{3})+|\d{4,}"
# "285,000-295,000 people per quarter": the amounts, then up to a few words, then the shorter period.
_STATED_SHORT = re.compile(rf"(?<![\d,])((?:{_AMOUNT})(?!\d)(?:\s*(?:to|-|\u2013)\s*(?:{_AMOUNT})(?!\d))?)[^.;|\n\d]{{0,30}}?"
                           r"\b(?:per|a|each|every)\s+(quarter|month)\b", re.I)
_YEARLY = re.compile(r"\byear(?:\s+(?:to|ended|ending))\b|\bin the (?:financial |fiscal |calendar )?year\b|\b(?:per|a|each) year\b|"
                     r"\bannual(?:ly)?\b|\b12 months\b|\bin (?:FY)?20\d\d[-\u2013]\d\d\b", re.I)
_SHORTER = re.compile(r"\bquarter(?:ly)?\b|\bmonth(?:ly)?\b(?<!12 months)", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n")
_URL = re.compile(r"https?://[^\s<>()\[\]\"'`|]+", re.I)


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _web_results(history: Any):
    """The results of the web calls, a sub-agent's included. Only a source can say what period its figure covers."""
    if isinstance(history, list):
        for item in history:
            yield from _web_results(item)
    elif isinstance(history, dict):
        if history.get("kind") == "tool" and str(history.get("tool") or "").startswith("web_"):
            yield history.get("full") if isinstance(history.get("full"), dict) else history.get("result")
        else:
            yield from _web_results(history.get("evidence") or [])


def _sentences(value: Any):
    """The sentences of the prose in a result. The queries a call echoes back are what was asked, not what a source says."""
    if isinstance(value, str):
        yield from _SENTENCE_END.split(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            if "quer" not in str(key).lower():
                yield from _sentences(item)
    elif isinstance(value, list):
        for item in value:
            yield from _sentences(item)


def _source_periods(sentences: list[str], value: float) -> set[str]:
    """The periods the sources give a figure equal to ``value``, each read within its own sentence: "year", "shorter".
    A sentence naming a year's period counts as a year's, whatever else it mentions."""
    periods: set[str] = set()
    for sentence in sentences:
        if not any(abs(_number(m.group(0)) - value) <= SAME_WITHIN * value for m in re.finditer(_AMOUNT, sentence)):
            continue
        if _YEARLY.search(sentence):
            periods.add("year")
        elif _SHORTER.search(sentence):
            periods.add("shorter")
    return periods


def yearly_totals_reported_shorter(answer: str, history: list) -> list[str]:
    """Each "N per quarter/month" whose N the sources give only as a year's total."""
    stated = list(_STATED_SHORT.finditer(answer or ""))
    if not stated:
        return []
    sentences = [s for result in _web_results(history) for s in _sentences(result) if re.search(_AMOUNT, s)]
    found = []
    for m in stated:
        for raw in re.findall(_AMOUNT, m.group(1)):
            value = _number(raw)
            if value >= SMALLEST_AMOUNT and _source_periods(sentences, value) == {"year"}:
                found.append(f"{raw} per {m.group(2).lower()}")
                break
    return found


def _address(url: str) -> str:
    bare = re.sub(r"^https?://(?:www\.)?", "", url.strip(), flags=re.I)
    return bare.rstrip(".,;:!?*_/").lower()


def unread_links(answer: str, history: list, goal: str) -> list[str]:
    """Web addresses in the answer that no tool returned and the person did not give."""
    urls = list(dict.fromkeys(u.rstrip(".,;:!?*_") for u in _URL.findall(answer or "")))
    if not urls:
        return []
    seen = html.unescape(grounding.evidence_text(history or [], goal)).replace("\\/", "/").lower()
    return [u for u in urls if _address(html.unescape(u)) not in seen]


# A question that asks for a period's average ("monthly average", "average monthly"), not for one against an average.
_AVERAGE_ASKED = re.compile(r"\b(?:(monthly|weekly|quarterly|annual)[ -]+(?:average|mean)|(?:average|mean)[ -]+"
                            r"(monthly|weekly|quarterly|annual))\b", re.I)
# How a cell reduces a period to one value: resample or period grouping followed by last/mean, or an agg of that name.
_REDUCED = re.compile(r"\.resample\((?:[^()]|\([^()]*\))*\)(?:\[[^\]]*\])*\s*\.\s*(last|mean)\b"
                      r"|\b(?:to_period|Grouper)\([^)\n]*\)[\s\S]{0,80}?\.(last|mean)\("
                      r"|\.agg(?:regate)?\(\s*(?:\{[^}\n]{0,120}?)?['\"](last|mean)['\"]"
                      r"|\bagg\s*=\s*['\"](last|mean)['\"]")
# Other ways of keeping only a period's last value.
_END_TAKEN = re.compile(r"\.asfreq\(\s*['\"](?:W|M|ME|BM|BME|Q|QE|A|Y|YE)\b|\b(?:to_period|Grouper)\([^)\n]*\)[\s\S]{0,80}?\.tail\(\s*1\s*\)")
_FORECASTS = ("timesfm_forecast", "backtest_series", "forecast_report", "calibrate_intervals")


def _calls(history: list):
    for h in history:
        if isinstance(h, dict) and h.get("kind") == "subagent":
            yield from _calls(h.get("evidence") or [])
        elif isinstance(h, dict) and h.get("kind") == "tool":
            yield h


# Tools whose success means a Prophet forecaster ran: TimesFM, or the season simulation with its own labelled block.
_FORECASTERS = ("timesfm_forecast", "forecast_report", "backtest_series", "panel_backtest", "calibrate_intervals",
                "control_lab", "driver_scan", "simulate_season")


def timesfm_not_run(history: list) -> str | None:
    """The line for a forecast answered without TimesFM, or None when a forecaster ran.

    Motivation (AUD/USD run, 2026-12-31): a run delivered a random walk it wrote in a code cell and never said TimesFM had not
    been run. Read from the tool calls, a sub-agent's included."""
    calls = list(_calls(history or []))
    if any(h.get("tool") in _FORECASTERS and not h.get("error") for h in calls):
        return None
    head = ("TimesFM gave no result for this answer" if any(h.get("tool") in _FORECASTERS for h in calls)
            else "TimesFM was not run for this answer")
    code = any(h.get("tool") == "sandbox_python" and not h.get("error") for h in calls)
    return head + (": any forecast figures here come from the run's own code or the model's judgement." if code else ".")


def month_end_given_as_average(goal: str, history: list) -> str | None:
    """What to say when the question asks for period averages and the forecast's series holds period-end values; else None.

    Motivation (AUD/USD run, 2026-12-31): every series was built with the last value of each month and the answer called the
    forecast a monthly average. The series is traced back through the files each cell carried. A mean anywhere on that path
    says nothing, since the last values may then belong to a covariate."""
    asked = _AVERAGE_ASKED.search(goal or "")
    if not asked:
        return None
    cells: dict[str, dict] = {}
    pending: list[str] = []
    for h in _calls(history or []):
        args = h.get("args") if isinstance(h.get("args"), dict) else {}
        result = h.get("result") if isinstance(h.get("result"), dict) else {}
        if h.get("tool") == "sandbox_python" and isinstance(result.get("run_id"), str):
            cells[result["run_id"]] = args
        elif h.get("tool") in _FORECASTS:
            sources = args.get("source") if isinstance(args.get("source"), list) else [args.get("source")]
            pending += [s["run_id"] for s in sources if isinstance(s, dict) and s.get("run_id")]
    how: set[str] = set()
    seen: set[str] = set()
    while pending:
        run_id = pending.pop()
        if run_id in seen or run_id not in cells:
            continue
        seen.add(run_id)
        args = cells[run_id]
        code = str(args.get("code") or "")
        how.update(next(g for g in found if g) for found in _REDUCED.findall(code))
        how.update(["last"] if _END_TAKEN.search(code) else [])
        carried = args.get("carry") if isinstance(args.get("carry"), list) else []
        pending += [c["run_id"] for c in carried if isinstance(c, dict) and isinstance(c.get("run_id"), str)]
    if "last" not in how or "mean" in how:
        return None
    period = (asked.group(1) or asked.group(2)).lower()
    return (f"the question asks for a {period} average, and the forecast's series was built from the last value of each "
            "period, not its average")


# Tools whose results hold ranges a forecast or a backtest returned (a market read holds the market's own).
_RANGE_TOOLS = (*_FORECASTERS, "scenario_forecast", "market_benchmark")
# A sentence that states a forecast's own interval, not any pair of numbers ("target range of 4.25-4.50%").
_STATED_INTERVAL = re.compile(r"\b(?:prediction|forecast|confidence|credible)\s+(?:interval|band|range)\b|"
                              r"\b\d{2}\s?%\s+(?:(?:prediction|forecast|confidence|credible)\s+)?(?:interval|band|range)\b", re.I)
_BRACKETED = re.compile(r"\[\s*\$?(\d[\d,]*(?:\.\d+)?)\s*,\s+\$?(\d[\d,]*(?:\.\d+)?)\s*\]")
_BOUND_KEYS = (("q10", "q90"), ("0.1", "0.9"), ("0.05", "0.95"), ("lower", "upper"), ("lo", "hi"), ("low", "high"),
               ("q05", "q95"), ("q025", "q975"), ("lower_80", "upper_80"), ("lower_95", "upper_95"))
RANGES_NAMED = 3
_COUNT_BEFORE = re.compile(r"\b(?:month|step|day|week|quarter|year|horizon)s?\s*\**$", re.I)   # "month 1 to 9,948" is no range
_CENTRE_BEFORE = re.compile(r"\b(?:cent(?:re|er)(?:d|s)?|central|point)\b[^,;()]{0,24}$", re.I)   # a centre, not an interval
_HEDGED = re.compile(r"(?:\broughly|\babout|\baround|\bapproximately|~)\s*\**\$?$", re.I)
_HEDGE_SLACK = 0.02      # a bound said as "roughly" may be a tool's figure rounded to two or three digits
_UNIT_AFTER = re.compile(r"\b(thousand|million|billion|trillion|bn|mn)\b|(?<=\d)\s?([km])\b|(%|\bper ?cent)", re.I)
_UNIT_SCALE = {"thousand": 1e-3, "k": 1e-3, "million": 1e-6, "m": 1e-6, "mn": 1e-6, "billion": 1e-9, "bn": 1e-9,
               "trillion": 1e-12}


def _scales(said: str) -> list[float]:
    """The factors a tool's figure may carry to be the one said: 1, plus the unit or the percentage the words name."""
    out = [1.0]
    for word, letter, percent in _UNIT_AFTER.findall(said):
        out.append(100.0 if percent else _UNIT_SCALE[(word or letter).lower()])
    return out


def _bounds(value: Any, out: list) -> None:
    """Every (low, high) pair a result holds, scalar or in two parallel lists."""
    if isinstance(value, dict):
        for low, high in _BOUND_KEYS:
            a, b = value.get(low), value.get(high)
            pairs = zip(a, b) if isinstance(a, list) and isinstance(b, list) else [(a, b)]
            for x, y in pairs:
                if isinstance(x, (int, float)) and isinstance(y, (int, float)) and abs(x) < 1e18 and abs(y) < 1e18:
                    out.append((float(x), float(y)))
        for v in value.values():
            _bounds(v, out)
    elif isinstance(value, list):
        for v in value:
            _bounds(v, out)


def untooled_ranges(answer: str, history: list) -> str | None:
    """The line for a forecast interval in the answer that no forecast or backtest tool returned; None when there is none.

    Motivation (AUD/USD run, 2026-12-31): a sub-agent typed "band = 0.02" into its code and the answer called the result an
    80% prediction interval; the cell printed it, so the figure check passed it. Logic: only sentences that state an interval
    are read; a range named as the market's, a forecaster's or history's is left; table rows are left. A note, never a block."""
    from prophet_agent.runtime import prediction_quality as pq
    returned: list[tuple[float, float]] = []
    for h in _calls(history or []):
        if h.get("tool") in _RANGE_TOOLS:
            _bounds(h.get("result"), returned)
            _bounds(h.get("full"), returned)
    for row in pq.delivered_rows(history) or []:
        _bounds(row, returned)
    returned += pq._other_ranges(history)
    loose: list[str] = []
    for line in (answer or "").split("\n"):
        if line.lstrip().startswith("|"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if not _STATED_INTERVAL.search(sentence):
                continue
            for m in [*_BRACKETED.finditer(sentence), *pq._value_pairs(sentence)]:
                if pq._OTHER_RANGE.search(sentence[max(0, m.start() - 80):m.start()]):
                    continue
                before = sentence[max(0, m.start() - 20):m.start()]
                if _CENTRE_BEFORE.search(sentence[max(0, m.start() - 40):m.start()]):
                    continue
                a, b = m.group(1).rstrip(",."), m.group(2).rstrip(",.")
                x, y = float(a.replace(",", "")), float(b.replace(",", ""))
                if x >= y or _COUNT_BEFORE.search(before):
                    continue
                slack = _HEDGE_SLACK if _HEDGED.search(before) else 0.0
                said = sentence[m.start():m.end() + 12]
                if not any((pq._rounds_to(a, lo * k) or abs(x - lo * k) <= slack * abs(lo * k))
                           and (pq._rounds_to(b, hi * k) or abs(y - hi * k) <= slack * abs(hi * k))
                           for lo, hi in returned for k in _scales(said)):
                    loose.append(f"{a} to {b}")
    # A range tied to no step and held by no step of the pack: the pack check no longer blocks on it (owner, 2027-01-01).
    for found in (pq._range_findings(answer or "", history) or ([], []))[1]:
        a, b = (t.rstrip(",.") for t in found["tokens"])
        if not any(pq._rounds_to(a, lo) and pq._rounds_to(b, hi) for lo, hi in returned):
            loose.append(f"{a} to {b}")
    if not loose:
        return None
    named = list(dict.fromkeys(loose))[:RANGES_NAMED]
    return f"Note: no forecast or backtest tool in this run returned the range {', '.join(named)}."


FIGURES_LISTED = 20


def unprinted_figures(answer: str, figures: list) -> str | None:
    """The line naming the figures in the answer that no call printed; None when there is none.

    Motivation (AUD/USD run, 2026-12-31): the model wrote a whole backtest no cell had run. The answer was partial and the
    figures were listed on the result, which the console does not show. A note, never a block: some are correct sums."""
    held = [f for f in dict.fromkeys(str(f) for f in figures or []) if f in (answer or "")]
    if not held:
        return None
    more = len(held) - FIGURES_LISTED
    named = ", ".join(held[:FIGURES_LISTED]) + (f" and {more} more" if more > 0 else "")
    return f"Note: these figures were not printed by any tool in this run, so check them before relying on them: {named}."
