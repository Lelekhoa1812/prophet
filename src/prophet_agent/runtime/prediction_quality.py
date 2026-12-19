"""Two blocking checks on a prediction before the lead's answer leaves: it is drawn, and it is not a flat line without a search.

Motivation vs Logic
Motivation (owner review, 2026-11-27): a flat horizontal centre line is "unacceptable for most of the time", and a prediction
that arrives as a table with no chart (the EPL mission) is not delivered. The earlier gates stopped a flat line only until a
driver test ran, and only a forecast_report pack made a chart; a league simulation made none.
Logic:
1. ``check_prediction_chart``: once a forecast, a pack or a season simulation exists, an image file (PNG or SVG) written at or
   after it must exist. A league gets a club-compared chart (expected points with the 10 to 90 range per club, and the
   position it is expected to finish in), made in sandbox_python from the simulation's own figures.
2. ``check_flat_centre``: when the delivered single-series centre line does not move visibly against its band, the finish is
   held until at least FLAT_STRATEGIES different ways of finding the shape were tried (trend rules, drivers, seasonality,
   steps and regimes, a blend, cleaning, outside research). The check names the ones not yet tried. A line that stays flat
   after that is allowed with the level sentence the earlier gate already requires.
Both run for the lead only (goal.py passes them with the horizon checks). They add no tool and never ask the model."""
from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import math
import os
import re
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from prophet_agent.datasets import DatasetStore
from prophet_agent.runtime import contracts, driver_quality
from prophet_agent.runtime.contracts import _check, _ok_result

FLAT_STRATEGIES = 4
CHART_SUFFIXES = (".png", ".svg")
# Owner choice (2026-11-27): the fundamentals check warns on the first live rounds, so what missions reach on their own is
# measured before it blocks. PROPHET_FUNDAMENTALS_GATE=block makes it a hard block.
# Measured (round 20261128-063203, warn mode): SPX, EPL and GOLD never called driver_map, and SPX delivered a drift line that
# the evaluator judged met. The check blocks by default now; PROPHET_FUNDAMENTALS_GATE=warn turns it back into a warning.
FUNDAMENTALS_SEVERITY = "warn" if os.environ.get("PROPHET_FUNDAMENTALS_GATE", "block").strip().lower() == "warn" else "block"

PREDICTION_TOOLS = ("forecast_report", "timesfm_forecast", "simulate_season", "scenario_forecast")

# Each strategy: (key, what to do). Whether it was tried is read from successful calls only (``_tried``): a forecasting
# attempt, not a word in a scan, a brief or a default argument. Round 22 (AURATE, AUUNEMP): a first version matched words
# ("trend" in a scan cell, the backtest's default "combine", open-data searches) and passed every flat line.
_STRATEGIES: tuple[tuple[str, str], ...] = (
    ("trend", "a trend rule on the cleaned history (damped trend, recent drift, momentum or a pull to a long-run level) scored "
              "on rolling origins"),
    ("steps", "a step path where the series moves in decisions or regimes (policy rates, prices set in rounds, level shifts): "
              "when the next steps are, how large, and the probability of each"),
    ("seasonal", "the cycle or calendar (season profile, day of week, holidays, fixtures) added back to the level"),
    ("drivers", "outside drivers: a related series, a leading indicator, rates, weather, fixtures, saved as covariates and "
                "scored with control_lab (with_covariates)"),
    ("blend", "a combination of several forecasters (TimesFM, a trend rule, a seasonal rule, a gradient-boosted model) weighted "
              "by rolling-origin error, delivered with forecast_report centre 'blend'"),
    ("cleaning", "cleaning before fitting: outliers (Hampel or winsorising), recording breaks, a smoothed or filtered level "
                 "(local level or Kalman), revisions and missing months, scored against the raw series"),
    ("research", "outside research for what the history cannot show (scheduled events, policy path, consensus, fixtures)"),
)
TRENDING = ("drift", "damped_trend", "recent_drift", "momentum", "mean_reversion")
_STEP_CODE = re.compile(r"step_path|stepwise|piecewise|markov|MarkovRegression|\bhmm\b|regime_switch|meeting|decision_dates", re.I)
_SEASON_CODE = re.compile(r"\bSTL\(|seasonal_decompose|fourier|holiday|season_profile|seasonal_naive", re.I)
_BLEND_CODE = re.compile(r"GradientBoosting|HistGradient|lightgbm|LGBM|xgboost|ensemble|stacking|weighted_average", re.I)
_CLEAN_CODE = re.compile(r"hampel|winsor|\.clip\(|kalman|UnobservedComponents|savgol|rolling\([^)]*\)\.median|interpolate\(", re.I)


def _flatten(history: Any) -> list[dict]:
    return [h for h in contracts.with_delegated(history) if isinstance(h, dict)]


def _lists_chart(h: dict) -> bool:
    res = h.get("result") if h.get("kind") == "tool" else None
    if not isinstance(res, dict):
        return False
    for key in ("outputs", "files"):
        for o in res.get(key) or []:
            path = o.split(" (")[0] if isinstance(o, str) else o.get("path") if isinstance(o, dict) else None
            if isinstance(path, str) and Path(path).suffix.lower() in CHART_SUFFIXES:
                return True
    return False


def check_prediction_chart(history: Any) -> dict | None:
    """Blocks while a prediction exists and no chart was written at or after it. None when there is no prediction yet."""
    flat = _flatten(history)
    last = None
    league = False
    for i, h in enumerate(flat):
        for tool in PREDICTION_TOOLS:
            if _ok_result(h, tool) is not None:
                last, league = i, tool == "simulate_season"
    if last is None:
        return None
    if any(_lists_chart(h) for h in flat[last:]):
        return _check("prediction_charted", True, "a chart of the prediction was written")
    if league:
        how = ("the league simulation gave a table and no picture. Draw a club-compared chart in sandbox_python from the "
               "simulation's figures (matplotlib, save to out/): for every club the expected final points with its 10 to 90 "
               "range, sorted by expected position, with the current points marked, and a second panel of the chance of each "
               "finishing place or of the title, top four and relegation. Then name the chart in the answer")
    else:
        how = ("the forecast was given as numbers only. Build the pack with forecast_report (it draws the history, the centre "
               "line and the 10 to 90 band), or draw the chart in sandbox_python and save it to out/. Then name the chart in "
               "the answer")
    return _check("prediction_charted", False, how)


def _flat_centre(history: Any) -> bool:
    """True when the newest single-series pack's drawn centre line does not move visibly against its band."""
    moves = contracts._drawn_line_moves([h for h in history if isinstance(h, dict)] if isinstance(history, list) else [])
    return moves is not None and not moves[0]


def _ok_call(h: dict) -> bool:
    if h.get("kind") != "tool" or h.get("error") or "result" not in h:
        return False
    res = h["result"]
    return not (isinstance(res, dict) and res.get("ok") is False)


def _combination_weights(h: dict) -> dict:
    """The member weights of a forecast_report combination, or {}."""
    res = h.get("result") if h.get("tool") == "forecast_report" and isinstance(h.get("result"), dict) else {}
    comb = res.get("combination") if isinstance(res.get("combination"), dict) else {}
    w = comb.get("weights")
    return {k: v for k, v in w.items() if isinstance(v, (int, float))} if isinstance(w, dict) else {}


def _scored_trend(h: dict) -> bool:
    """A trend rule scored on rolling origins: a member of a combination with weight, or a model of a backtest_series."""
    if any(k in TRENDING and v > 0 for k, v in _combination_weights(h).items()):
        return True
    res = h.get("result") if h.get("tool") == "backtest_series" and isinstance(h.get("result"), dict) else {}
    models = res.get("models") if isinstance(res.get("models"), dict) else {}
    return any(k in TRENDING for k in models)


def _tried(key: str, h: dict) -> bool:
    tool, args = h.get("tool"), h.get("args") if isinstance(h.get("args"), dict) else {}
    code = str(args.get("code") or "") if tool == "sandbox_python" else ""
    if key == "trend":
        # Round 20261129-203444 (AUUNEMP): the combination weighed drift (0.12) and mean reversion (0.13) on 94 rolling
        # origins, and the check counted no trend tried, so a flat line was held for 599 steps. A trend rule the backtest
        # scored is a trend tried.
        tc = (h.get("result") or {}).get("tilt_check") if tool == "forecast_report" and isinstance(h.get("result"), dict) else None
        centre = args.get("centre")
        return bool(tc) or (tool == "forecast_report" and isinstance(centre, str) and centre in TRENDING) or _scored_trend(h)
    if key == "steps":
        return bool(_STEP_CODE.search(code))
    if key == "seasonal":
        return (tool in ("backtest_series", "forecast_report", "control_lab", "timesfm_forecast")
                and bool(args.get("season") or args.get("period"))) or bool(_SEASON_CODE.search(code))
    if key == "drivers":
        return contracts._signal_searched([h])
    if key == "blend":
        # The backtest-weighted combination of three or more forecasters is the blend this strategy names.
        return (tool == "forecast_report" and (args.get("centre") == "blend" or isinstance(args.get("centre"), dict))) \
            or len(_combination_weights(h)) >= 3 or bool(_BLEND_CODE.search(code))
    if key == "cleaning":
        return bool(args.get("ignore_ranges")) or bool(_CLEAN_CODE.search(code))
    if key == "research":
        return tool in contracts.RESEARCH_TOOLS
    return False


def strategies_tried(history: Any) -> list[str]:
    """The keys of the strategies successful calls show (sub-agents' calls included)."""
    calls = [h for h in _flatten(history) if _ok_call(h)]
    return [key for key, _what in _STRATEGIES if any(_tried(key, h) for h in calls)]


def check_flat_centre(history: Any) -> dict | None:
    """Blocks a flat delivered centre line until FLAT_STRATEGIES different strategies were tried. None when the line moves or
    no single-series pack exists."""
    if not _flat_centre(history):
        return None
    tried = strategies_tried(history)
    if len(tried) >= FLAT_STRATEGIES:
        return _check("centre_not_flat", True, f"the centre line is flat after {len(tried)} strategies: {', '.join(tried)}")
    todo = [(k, what) for k, what in _STRATEGIES if k not in tried]
    menu = "; ".join(f"{k}: {what}" for k, what in todo[:5])
    return _check("centre_not_flat", False,
                  f"the centre line is a flat horizontal line, which is not an acceptable prediction ({len(tried)} of "
                  f"{FLAT_STRATEGIES} strategies tried: {', '.join(tried) or 'none'}). Keep going until the line has a shape "
                  f"the evidence supports (a trend, steps, a cycle). Try: {menu}. Backtest each on rolling origins, deliver the "
                  "best, and rebuild the pack with it as the centre")


DRIVER_GOAL = re.compile(r"\bdrivers?\b|\bsignals?\b|what moves|\bfactors?\b|\bleading indicators?\b", re.I)


DRIVEN_DOMAINS = ("policy_rate", "labour_market", "precious_metal", "equity_index", "currency", "commodity",
                  "inflation", "growth", "bond_yield", "housing", "crypto", "single_stock")


def check_signals_gathered(history: Any, goal: str = "") -> dict | None:
    """Outside signals were gathered for a single-series prediction. A goal that asks for the drivers or signals ("Search for
    the signals that move it") needs a driver tested as a covariate (a successful control_lab with_covariates or a call that
    passed covariates), and blocks without one; round 22: GOLD searched only for the price series and AURATE downloaded the
    Australian 10-year yield and never tested it. Any other prediction made from the series' own history only, with no
    driver tested and no outside research, gets a warning. None when there is no prediction or the condition holds."""
    flat = _flatten(history)
    if not any(_ok_result(h, t) is not None for h in flat for t in ("forecast_report", "timesfm_forecast")):
        return None
    tried = set(strategies_tried(history))
    from prophet_agent.research import driver_families as dfam
    # A macro or market target is driven by outside forces whatever the request's wording: live SPX (round 20261128-063203)
    # asked only to "compare against the simple rules" and delivered a drift line with no driver tested.
    if DRIVER_GOAL.search(goal or "") or dfam.detect(goal or "") in DRIVEN_DOMAINS:
        if "drivers" in tried:
            return _check("signals_gathered", True, "a driver was tested as a covariate")
        return _check("signals_gathered", False,
                      "the target is moved by outside drivers (or the request asks for them), and none was tested. Download the "
                      "candidates (related and leading series, rates, the dollar, prices, survey or consensus data), align "
                      "them to the target's dates, save them as covariates with the series, and score them with control_lab "
                      "(with_covariates); keep those that win, and say which were tested and dropped")
    if tried & {"drivers", "research"}:
        return None
    return _check("signals_gathered", False,
                  "the prediction uses the series' own history only. Gather outside signals (related and leading series, "
                  "calendar and weather, scheduled events, consensus), keep those that win on rolling origins, and combine them",
                  "warn")


# The grain a goal asks for, and the step lengths in days that deliver it.
_GRAINS: tuple[tuple[str, re.Pattern[str], tuple[float, float]], ...] = (
    ("monthly", re.compile(r"\bmonth[- ]by[- ]month\b|\bmonthly\b|\b(?:per|each|every) month\b", re.I), (28.0, 31.5)),
    ("quarterly", re.compile(r"\bquarter[- ]by[- ]quarter\b|\bquarterly\b|\b(?:per|each|every) quarter\b", re.I), (89.0, 92.5)),
    ("weekly", re.compile(r"\bweek[- ]by[- ]week\b|\bweekly\b|\b(?:per|each|every) week\b", re.I), (6.5, 7.5)),
    ("yearly", re.compile(r"\byear[- ]by[- ]year\b|\byearly\b|\bannual(?:ly)?\b|\b(?:per|each|every) year\b", re.I), (364.0, 366.5)),
)


def check_grain(goal: str, history: Any) -> dict | None:
    """The standing single-series forecast runs at the grain the goal asks for ("month by month", "quarterly", "weekly").

    Panel round 22 (SPX, 2026-11-27): "forecast it month by month over the next 2 years" was delivered as 504 business-day
    points, and the answer called them 24 months; the horizon check converted the span and passed. A step finer than the grain
    asked blocks (aggregate first: the month-end close for a price or index, the mean for a rate, the sum for a flow, then
    forecast in that grain). A step coarser than asked is a warning (derive the finer path, or say only the coarser grain is
    published). None when the goal names no grain, names several, or no forecast with a recorded step stands."""
    from prophet_agent.runtime import goal as goal_mod
    asked = [(name, span) for name, pattern, span in _GRAINS if pattern.search(goal or "")]
    if len(asked) != 1:
        return None
    name, (lo, hi) = asked[0]
    plan = goal_mod._plan_horizon([h for h in history if isinstance(h, dict)] if isinstance(history, list) else [])
    if plan is None:
        return None
    step = goal_mod._series_step(plan[1])
    if step is None:
        return None
    days = float(step[0])
    if lo <= days <= hi:
        return _check("grain_matches_request", True, f"the forecast is {name}, as asked")
    if days < lo:
        return _check("grain_matches_request", False,
                      f"the request asks for a {name} forecast, but the standing forecast steps every {days:g} days "
                      f"({plan[0]} periods). Aggregate the series to {name} first (the period-end close for a price or "
                      f"index, the mean for a rate, the sum for a flow), save it, and forecast it in {name} periods; then "
                      "rebuild the pack and describe the periods as they are")
    return _check("grain_matches_request", False,
                  f"the request asks for a {name} forecast, but the series steps every {days:g} days. Derive the {name} "
                  "path (temporal disaggregation such as Denton, or a related series published at that grain) or say "
                  f"plainly that only a coarser grain is published", "warn")


_NUMBER = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?")
_RANGE_PAIR = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*%?\s*(?:to|–|—|-|and)\s*\$?(\d[\d,]*(?:\.\d+)?)", re.I)
_PERCENTILE_PAIRS = {("10", "90"), ("5", "95"), ("20", "80"), ("25", "75"), ("2.5", "97.5")}   # names of a band, not values
_RANGE_WORD = re.compile(r"\brange\b|\bband\b|\binterval\b|\b10(?:th)?\s*(?:–|-|to)\s*90|\bp10\b", re.I)


def _value_pairs(sentence: str):
    """The "A to B" pairs of a sentence that are values, not dates, quarters or years.

    Round 20261129-150148 (VNUNEMP): "8 quarters (2026-Q4 to 2028-Q3) ... an 80% range of 2.04% - 2.40%" had its date span
    replaced by the band ("2026-Q2 to 2-Q3"), because "4 to 2028" was the first pair in the sentence."""
    for m in _RANGE_PAIR.finditer(sentence):
        before = sentence[m.start(1) - 1] if m.start(1) > 0 else " "
        after = sentence[m.end(2)] if m.end(2) < len(sentence) else " "
        if before.isalpha() or before in "-/" or after.isalpha() or after in "-/":
            continue
        if any(re.fullmatch(r"(?:19|20)\d{2}", m.group(k)) for k in (1, 2)):
            continue
        if (m.group(1), m.group(2)) in _PERCENTILE_PAIRS:
            continue
        yield m


def _delivered_band(history: Any) -> tuple[float, float] | None:
    """(q10, q90) at the last step of the newest single-series pack, or of a newer scenario_forecast built on it, or None."""
    for h in reversed(history if isinstance(history, list) else []):
        sc = _ok_result(h, "scenario_forecast") if isinstance(h, dict) else None
        if isinstance(sc, dict) and isinstance(sc.get("end"), dict):
            try:
                return float(sc["end"]["q10"]), float(sc["end"]["q90"])
            except (KeyError, TypeError, ValueError):
                return None
        if isinstance(h, dict) and isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            q = ((full.get("forecast") or {}).get("quantiles") or {}) if isinstance(full.get("forecast"), dict) else {}
            lo, hi = q.get("0.1"), q.get("0.9")
            if isinstance(lo, list) and isinstance(hi, list) and lo and hi:
                return float(lo[-1]), float(hi[-1])
            return None
    return None


def _stated(text: str, value: float) -> bool:
    """True when the answer states ``value`` at some precision it uses (rounded to the number's own decimals)."""
    for m in _NUMBER.finditer(text):
        raw = m.group(0).replace(",", "")
        try:
            n = float(raw)
        except ValueError:
            continue
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        step = 0.5 * 10 ** (-decimals)
        # Round 20261129-150148 (VNUNEMP): the pack ended at 2.173 to 2.343 and the answer said "2.04% - 2.40%"; the check
        # passed because the bare "2" of "2 windows" rounds to 2.173. A figure stands for a value only when its rounding is
        # fine enough for that value (2.2 for 2.173, not 2).
        if (abs(n - value) <= step + 1e-9 and step <= ROUNDING_SHARE * abs(value)) or abs(n - value) <= 0.005 * abs(value):
            return True
    return False


ROUNDING_SHARE = 0.025    # a written figure's half-step may be at most this share of the value it stands for


def _like(token: str, value: float) -> str:
    """``value`` printed like ``token``: its decimals and its thousands separator."""
    raw = token.replace(",", "")
    dec = len(raw.split(".")[1]) if "." in raw else 0
    return f"{value:,.{dec}f}" if "," in token else f"{value:.{dec}f}"


# Named for the first step only: "the next year" or "the current range" are the whole horizon, not its first step.
_FIRST_STEP = re.compile(r"\b(?:first (?:step|period|month|quarter)|next (?:step|period|month|quarter)|one-month|one month|"
                         r"month ahead|near-term)\b", re.I)


def _first_step(sentence: str, pair: Any) -> bool:
    """True when the range in ``pair`` is named for the first step, not the end of the horizon.

    Live (AURATE b994aeeb, round 20261209-212919): the answer said "a 10-90% range of 4.60% to 5.08% at the first step and
    4.60% to 5.08% at the five-year horizon". The pack ends at 1.75 to 7.57. replace_band took the first pair, so the first step
    was rewritten to the end's range and the five-year range was never corrected."""
    lead = re.split(r" and |;", sentence[max(0, pair.start() - 40):pair.start()])[-1]
    tail = re.split(r" and |,|;|\.(?!\d)", sentence[pair.end():pair.end() + 40], maxsplit=1)[0]
    return bool(_FIRST_STEP.search(lead) or _FIRST_STEP.search(tail))


def replace_band(answer: str, history: Any) -> str:
    """The answer with its first stated range replaced by the delivered pack's end-of-horizon 10th and 90th percentiles.

    Round 20261129-125726 (GOLD): after two rewrites the answer still gave "an 80% range of $3,621 to $4,653": 3,621 is the
    options-implied range one month ahead, and the pack ends at 3,670 to 5,824. The range is stored data, so the pair in the
    first sentence that states a range is replaced, printed like the figures it replaces. Unchanged when no pack or range."""
    text = answer if isinstance(answer, str) else ""
    band = _delivered_band(history)
    if band is None:
        return text
    lo, hi = band
    for m in re.finditer(r"(?:[^.\n]|\.(?=\d))+[.\n]?", text):          # a decimal point does not end a sentence
        sent = m.group(0)
        pair = next((p for p in _value_pairs(sent) if not _first_step(sent, p)), None) if _RANGE_WORD.search(sent) else None
        if not pair:
            continue
        a, b = pair.span(1), pair.span(2)
        new = (sent[:a[0]] + _like(pair.group(1), lo) + sent[a[1]:b[0]] + _like(pair.group(2), hi) + sent[b[1]:])
        return text[:m.start()] + new + text[m.end():]
    return text


def check_answer_band(answer: str, history: Any) -> dict | None:
    """The answer that states a range must state the range the delivered pack ends with.

    Panel round 22 (AUUNEMP, 2026-11-27): the pack and its chart end at 2.63 to 8.23, and the answer said "a likely range of
    4.3% to 5.5% by October 2028", figures from an earlier draft with no tool behind them. Blocks when the answer states a
    range (a range word and an "A to B" pair) and neither the delivered end-of-horizon 10th nor 90th percentile appears in it.
    None when no single-series pack or no range is stated."""
    text = answer if isinstance(answer, str) else ""
    band = _delivered_band(history)
    if band is None or not (_RANGE_WORD.search(text) and next(_value_pairs(text), None)):
        return None
    lo, hi = band
    if _stated(text, lo) and _stated(text, hi):
        return _check("answer_band_matches_pack", True, "the answer states the delivered end-of-horizon range")
    return _check("answer_band_matches_pack", False,
                  f"the answer states a range, but the pack it delivers ends at {lo:.4g} to {hi:.4g} (10th to 90th "
                  "percentile at the last step) and the answer does not state those figures. State the range the pack and "
                  "its chart show, or rebuild the pack that produced the range the answer gives")



def delivered_rows(history: Any) -> list[dict] | None:
    """[{date, point, q10, q90}] for each step of the delivered pack: the newest scenario_forecast's table, else the newest
    single-series forecast_report. None when neither holds a usable table."""
    for h in reversed(history if isinstance(history, list) else []):
        if not isinstance(h, dict):
            continue
        sc = _ok_result(h, "scenario_forecast")
        if isinstance(sc, dict):
            rows = []
            for r in sc.get("table") or []:
                try:
                    rows.append({"date": str(r.get("date") or "")[:10], "point": float(r["median"]),
                                 "q10": float(r["q10"]), "q90": float(r["q90"])})
                except (KeyError, TypeError, ValueError, AttributeError):
                    return None
            return rows or None
        res = _ok_result(h, "forecast_report")
        if not isinstance(res, dict) or res.get("n_series"):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
        point, q = fc.get("point"), fc.get("quantiles") or {}
        lo, hi = q.get("0.1"), q.get("0.9")
        if not (isinstance(point, list) and isinstance(lo, list) and isinstance(hi, list) and len(point) == len(lo) == len(hi)):
            return None
        dates = fc.get("future_dates") if isinstance(fc.get("future_dates"), list) and len(fc["future_dates"]) == len(point) \
            else [""] * len(point)
        try:
            return [{"date": str(d)[:10], "point": float(p), "q10": float(a), "q90": float(b)}
                    for d, p, a, b in zip(dates, point, lo, hi)] or None
        except (TypeError, ValueError):
            return None
    return None


_MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december")
_STEP_REF = re.compile(
    r"\b(?:month|step|quarter|period)\s+(\d{1,3})\b"
    r"|\b(first|1st|opening)\s+(?:month|step|quarter|period)\b|\b(early\s+on|initially|at\s+first|at\s+the\s+start)\b"
    r"|\b(?:the\s+)?(last|final|end(?:ing)?)\s+(?:month|step|quarter|period|of\s+the\s+(?:horizon|forecast|period))\b"
    r"|\b((?:by|at)\s+the\s+end)\b"
    r"|\b((?:19|20)\d{2})-(\d{2})\b"
    r"|\b(" + "|".join(m[:3] for m in _MONTH_NAMES) + r")[a-z]*\.?\s+((?:19|20)\d{2})\b", re.I)


def _step_named(text: str, rows: list[dict], last: bool = False) -> int | None:
    """The pack step a phrase names (month 1, the last month, October 2027, 2027-10), as an index into rows; None when it
    names none or a date outside the pack. ``last`` reads the reference nearest the end of the phrase."""
    found = list(_STEP_REF.finditer(text))
    m = (found[-1] if last else found[0]) if found else None
    if not m:
        return None
    if m.group(1):
        k = int(m.group(1)) - 1
        return k if 0 <= k < len(rows) else None
    if m.group(2) or m.group(3):
        return 0
    if m.group(4) or m.group(5):
        return len(rows) - 1
    if m.group(6):
        ym = f"{m.group(6)}-{m.group(7)}"
    else:
        ym = f"{m.group(9)}-{[n[:3] for n in _MONTH_NAMES].index(m.group(8).lower()[:3]) + 1:02d}"
    return next((k for k, r in enumerate(rows) if r["date"][:7] == ym), None)


_OTHER_RANGE = re.compile(r"\b(?:market|options?|implied|GVZ|VIX|futures|bank\s+bills?|OIS|consensus|forecasters?|"
                          r"economists?|banks?|analysts?|base\s+case|history|historical(?:ly)?|since|past)\b", re.I)


def _rounds_to(token: str, value: float) -> bool:
    """True when ``value`` rounded at the token's own precision is the token (2 for 1.567; 2.88 for 2.877), or the token is
    within half a per cent of it."""
    raw = token.replace(",", "")
    try:
        n = float(raw)
    except ValueError:
        return False
    dec = len(raw.split(".")[1]) if "." in raw else 0
    return round(value, dec) == round(n, dec) or abs(n - value) <= 0.005 * abs(value)


def _other_ranges(history: Any) -> list[tuple[float, float]]:
    """Ranges an answer may give beside the pack's: the market's implied ranges and the scenario base case's end."""
    out: list[tuple[float, float]] = []
    for h in history if isinstance(history, list) else []:
        r = _ok_result(h, "market_benchmark") if isinstance(h, dict) else None
        if isinstance(r, dict):
            for row in r.get("implied_range") or []:
                if isinstance(row, dict) and isinstance(row.get("q10"), (int, float)) and isinstance(row.get("q90"), (int, float)):
                    out.append((float(row["q10"]), float(row["q90"])))
        sc = _ok_result(h, "scenario_forecast") if isinstance(h, dict) else None
        if isinstance(sc, dict) and isinstance(sc.get("base_end"), dict):
            try:
                out.append((float(sc["base_end"]["q10"]), float(sc["base_end"]["q90"])))
            except (KeyError, TypeError, ValueError):
                pass
    return out


def _earlier_pack_ranges(history: Any, delivered: list[dict]) -> list[tuple[float, float]]:
    """Every step's (q10, q90) of the earlier forecast packs whose horizon differs from the delivered one (a quarterly pack
    beside a monthly one, round 20261129-163137 VNUNEMP)."""
    out: list[tuple[float, float]] = []
    hist = history if isinstance(history, list) else []
    for k, h in enumerate(hist):
        if not isinstance(h, dict) or not isinstance(_ok_result(h, "forecast_report"), dict):
            continue
        rows = delivered_rows(hist[:k + 1])
        if rows and len(rows) != len(delivered):
            out.extend((r["q10"], r["q90"]) for r in rows)
    return out


def _lead_text(answer: str) -> str:
    """The answer up to its outside-context section and the paragraphs code appends (market, accuracy check)."""
    cut = re.search(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?[ \t]*(?:outside context|what the market prices|accuracy check)",
                    answer, re.I | re.M)
    return answer[:cut.start()] if cut else answer


# Round 20261130-101126 (AUUNEMP): "the forecast centre stays near 4.8-4.9%" was refused as a range of no step; it is the
# span of the centre line (4.817 to 4.849), and the sentence went on to quote each step's own band.
# Round 20261130-204224 (AUUNEMP): "is forecast to stay near 4.8-5.1%" (the centre line's span, 4.83 to 5.09) was refused as a
# range of no step; "stay near", "remain around" and "hover" describe the centre line as plainly as the word "centre" does.
_CENTRE_SPAN = re.compile(r"\b(?:centre|center|central|median|midpoint|point forecast|centre line|middle|"
                          r"(?:stay|stays|staying|remain|remains|remaining|hover|hovers|hovering|sit|sits)\s+"
                          r"(?:near|around|about|close to|between|within|at))\b", re.I)


def _brackets_centre(pm: re.Match, rows: list[dict]) -> bool:
    """The pair, at its written precision, spans the centre line's lowest and highest values and no more than a rounding
    step beyond them."""
    pts = [r["point"] for r in rows if isinstance(r.get("point"), (int, float))]
    if not pts:
        return False
    lo_tok, hi_tok = pm.group(1).replace(",", ""), pm.group(2).replace(",", "")
    try:
        a, b = float(lo_tok), float(hi_tok)
    except ValueError:
        return False
    step = max(0.5 * 10 ** (-(len(lo_tok.split(".")[1]) if "." in lo_tok else 0)),
               0.5 * 10 ** (-(len(hi_tok.split(".")[1]) if "." in hi_tok else 0)))
    return a - step <= min(pts) and max(pts) <= b + step and min(pts) - a <= 2 * step + 1e-9 and b - max(pts) <= 2 * step + 1e-9


def _range_findings(answer: str, history: Any) -> tuple[list[dict], list[dict]] | None:
    """(named, unnamed) range pairs of the answer's lead that the delivered pack does not hold. A named pair is one the text
    beside it ties to a step (month 1, October 2027); it must equal that step's 10th and 90th percentiles. An unnamed pair
    must equal some step's. Pairs outside the pack's magnitude (dates, counts, history) are skipped."""
    rows = delivered_rows(history)
    if not rows:
        return None
    lows, highs = [r["q10"] for r in rows], [r["q90"] for r in rows]
    floor, ceil = min(lows), max(highs)
    span = max(ceil - floor, 1e-9)
    text = _lead_text(answer if isinstance(answer, str) else "")
    extra = _other_ranges(history)
    earlier = _earlier_pack_ranges(history, rows)
    named, unnamed = [], []
    for sm in re.finditer(r"(?:[^.\n]|\.(?=\d))+[.\n]?", text):
        sent = sm.group(0)
        if not _RANGE_WORD.search(sent):
            continue
        prev_end = 0
        for pm in _value_pairs(sent):
            before = sent[max(prev_end, pm.start() - 60):pm.start()]
            prev_end = pm.end()
            try:
                a, b = float(pm.group(1).replace(",", "")), float(pm.group(2).replace(",", ""))
            except ValueError:
                continue
            if not (a < b and floor - span <= a <= ceil + span and floor - span <= b <= ceil + span):
                continue
            if _OTHER_RANGE.search(before[-80:]) or any(_rounds_to(pm.group(1), x) and _rounds_to(pm.group(2), y)
                                                       for x, y in extra):
                continue          # the market's, a bank's or the scenario base case's range, named as such
            if _CENTRE_SPAN.search(re.split(r"[;(]|\bbut\b|\bwhile\b", before)[-1]) and _brackets_centre(pm, rows):
                continue          # the span of the centre line over the horizon ("the centre stays near 4.8-4.9%")
            after = sent[pm.end():pm.end() + 60]
            nxt = next(_value_pairs(after), None)
            after = after[:nxt.start()] if nxt else after
            k = _step_named(after, rows)
            if k is None:      # only the clause the pair is in: "rises to 5.27% by month 24, with a range of" names no step
                k = _step_named(re.split(r"[,;(]", before)[-1], rows, last=True)
            hit = {"text": pm.group(0), "start": sm.start() + pm.start(1), "spans": (pm.span(1), pm.span(2)),
                   "sentence_start": sm.start(), "tokens": (pm.group(1), pm.group(2))}
            if any(_rounds_to(pm.group(1), x) and _rounds_to(pm.group(2), y) for x, y in earlier):
                continue          # a range of an earlier pack of another grain or series that the answer also describes
            if k is not None:
                r = rows[k]
                if not (_rounds_to(pm.group(1), r["q10"]) and _rounds_to(pm.group(2), r["q90"])):
                    named.append({**hit, "step": k, "row": r})
            elif not any(_rounds_to(pm.group(1), r["q10"]) and _rounds_to(pm.group(2), r["q90"]) for r in rows):
                unnamed.append(hit)
    return named, unnamed


def check_answer_ranges(answer: str, history: Any) -> dict | None:
    """Every range the answer's lead gives for the forecast is a range the delivered pack holds, at the step it names.

    Round 20261129-163137 (GOLD): the pack ran from 3,911-4,396 in November 2026 to 3,649-5,730 in October 2027; the answer
    said the range "starts at $3,649 - $5,730 in month 1 and widens to $2,710 - $5,333 by month 12". The end-of-horizon check
    passed, because 3,649 and 5,730 were in the text, though labelled month 1, and 2,710 to 5,333 is in no pack. None when no
    pack or no range in the lead."""
    found = _range_findings(answer, history)
    if found is None:
        return None
    named, unnamed = found
    if not named and not unnamed:
        return None if not _RANGE_WORD.search(_lead_text(answer or "")) else \
            _check("answer_ranges_match_pack", True, "every range in the answer is one the delivered pack holds")
    rows = delivered_rows(history) or []
    parts = [f"{f['text']} is given for step {f['step'] + 1} ({f['row']['date']}), whose range is {f['row']['q10']:.4g} to "
             f"{f['row']['q90']:.4g}" for f in named]
    parts += [f"{f['text']} is the range of no step of the delivered pack" for f in unnamed]
    first, last = rows[0], rows[-1]
    return _check("answer_ranges_match_pack", False,
                  "; ".join(parts) + f". The pack's first step ({first['date']}) is {first['q10']:.4g} to {first['q90']:.4g} and "
                  f"its last ({last['date']}) {last['q10']:.4g} to {last['q90']:.4g}. Quote the pack's own ranges, each with "
                  "the step it belongs to")


def fix_named_ranges(answer: str, history: Any) -> str:
    """The answer with each range tied to a named step replaced by that step's stored 10th and 90th percentiles, printed like
    the figures replaced. Unnamed ranges are left for the composer (the check names them)."""
    text = answer if isinstance(answer, str) else ""
    found = _range_findings(text, history)
    if not found or not found[0]:
        return text
    rows = delivered_rows(history) or []
    if _earlier_pack_ranges(history, rows):
        # Round 20261129-163137 (VNUNEMP): a quarterly and a monthly pack; "the final quarter" of the quarterly forecast
        # would have been given the monthly pack's last range. With packs of two horizons the composer fixes it.
        return text
    for f in sorted(found[0], key=lambda f: -f["sentence_start"]):
        (a0, a1), (b0, b1) = f["spans"]
        base = f["sentence_start"]
        lo, hi = _like(f["tokens"][0], f["row"]["q10"]), _like(f["tokens"][1], f["row"]["q90"])
        text = text[:base + b0] + hi + text[base + b1:]
        text = text[:base + a0] + lo + text[base + a1:]
    return text


_MARKET_WORD = re.compile(r"\b(?:market|options?(?:-implied)?|implied|GVZ|VIX|risk[- ]neutral)\b", re.I)
_MODEL_WORD = re.compile(r"\b(?:model|pack|forecast|our|centre|scenario|base\s+case|backtest)(?:'s)?\b", re.I)
_SPAN_MONTHS = re.compile(r"\b(\d{1,2})[- ]?(month|year|m|y)s?\b|\b(one|two|three|six|twelve)[- ](month|year)s?\b", re.I)
_SPAN_WORDS = {"one": 1, "two": 2, "three": 3, "six": 6, "twelve": 12}


def _market_rows(history: Any) -> list[dict]:
    """The implied range rows ({months, q10, q90}) of the newest market benchmark, or []."""
    for h in reversed(history if isinstance(history, list) else []):
        r = _ok_result(h, "market_benchmark") if isinstance(h, dict) else None
        if isinstance(r, dict):
            rows = [x for x in r.get("implied_range") or [] if isinstance(x, dict)
                    and all(isinstance(x.get(k), (int, float)) for k in ("months", "q10", "q90"))]
            if rows:
                return rows
    return []


def _market_range_endpoint_matches(token: str, value: float) -> bool:
    """A market-range endpoint must match the benchmark at the precision the answer writes.

    Range endpoints are not covered by the answer's marked-approximation allowance. The generic `_rounds_to`
    helper also accepts values within 0.5%, which let an unmarked, materially rounded endpoint pass this check.
    """
    raw = token.replace(",", "")
    try:
        stated = float(raw)
    except ValueError:
        return False
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    return round(value, decimals) == round(stated, decimals)


_BRACKET_PRICE = re.compile(r"\s*(?::|=|\bat\b|\()\s*\d{1,3}(?:\.\d+)?\s*%")


def _market_findings(answer: str, history: Any) -> list[dict]:
    """Ranges the answer gives as the market's (options, implied, GVZ, VIX) that no implied range row of the benchmark holds,
    each with the row for the span it names (a 12-month range, the two-year range), or the pack's horizon when it names none.

    Round 20261129-185831 (GOLD): the benchmark's 12-month implied range was 3,029 to 5,563; the answer said GVZ "implies a
    12-month 10-90 range of $2,847-$5,921", worked out from today's 30-day volatility held flat, which the tool's note says
    it does not do. The range check skips market ranges by design, so nothing compared them."""
    rows = _market_rows(history)
    if not rows:
        return []
    lo, hi = min(r["q10"] for r in rows), max(r["q90"] for r in rows)
    pack = delivered_rows(history) or []
    from prophet_agent.runtime import market_block       # here, not at import: market_block imports this module
    own = ([(r["q10"], r["q90"]) for r in pack] + _other_ranges(history)
           + [(b["q10"], b["q90"]) for b in market_block.bracket_quantiles(history)])   # a bracket market's own range
    horizon = len(pack)
    out = []
    text = answer if isinstance(answer, str) else ""
    for sm in re.finditer(r"(?:[^.\n]|\.(?=\d))+[.\n]?", text):
        sent = sm.group(0)
        if not _MARKET_WORD.search(sent):
            continue
        prev_end = 0
        for pm in _value_pairs(sent):
            before = sent[max(prev_end, pm.start() - 50):pm.start()]
            prev_end = pm.end()
            try:
                a, b = float(pm.group(1).replace(",", "")), float(pm.group(2).replace(",", ""))
            except ValueError:
                continue
            if not (a < b and 0.5 * lo <= a <= 2 * hi and 0.5 * lo <= b <= 2 * hi):
                continue
            # Round 20261213-045056 (SPX): the driver view row "$6,500-$7,000: 46.5% (thin market)" is a bracket contract
            # quoted with its price, not a range the answer gives as the market's. A pair followed by its own percentage is
            # a bracket price; the bracket labels are checked against the stored prices elsewhere.
            if _BRACKET_PRICE.match(sent[pm.end():]):
                continue
            if any(_market_range_endpoint_matches(pm.group(1), r["q10"])
                   and _market_range_endpoint_matches(pm.group(2), r["q90"]) for r in rows):
                continue
            if any(_market_range_endpoint_matches(pm.group(1), x)
                   and _market_range_endpoint_matches(pm.group(2), y) for x, y in own):
                continue          # the model's own range, quoted beside the market's
            clause = re.split(r"[,;]|\)\s", before)[-1]          # "the model's first-month range ($3,647 - $4,653)"
            if _MODEL_WORD.search(clause) and not _MARKET_WORD.search(clause):
                continue
            months = None
            for m in _SPAN_MONTHS.finditer(sent[max(0, pm.start() - 80):pm.end() + 40]):
                n = int(m.group(1)) if m.group(1) else _SPAN_WORDS[m.group(3).lower()]
                months = n * (12 if (m.group(2) or m.group(4)).lower() in ("year", "y") else 1)
                break
            row = next((r for r in rows if r["months"] == (months or horizon)), None)
            out.append({"text": pm.group(0), "sentence_start": sm.start(), "spans": (pm.span(1), pm.span(2)),
                        "tokens": (pm.group(1), pm.group(2)), "row": row, "months": months or horizon})
    return out


def check_market_ranges(answer: str, history: Any) -> dict | None:
    """Every range the answer attributes to the market is one of the benchmark's implied ranges. None when no benchmark or no
    market range in the answer."""
    found = _market_findings(answer, history)
    if not found:
        return None
    parts = []
    for f in found:
        r = f["row"]
        parts.append(f"{f['text']} is given as the market's range, but the benchmark's {r['months']}-month implied range is "
                     f"{r['q10']:.4g} to {r['q90']:.4g}" if r else
                     f"{f['text']} is given as the market's range and is none of the benchmark's implied ranges")
    return _check("answer_market_range_matches_benchmark", False,
                  "; ".join(parts) + ". Quote the market benchmark's own implied range for the span named")


def fix_market_ranges(answer: str, history: Any) -> str:
    """The answer with each market range that names a span the benchmark carries replaced by the benchmark's implied range."""
    text = answer if isinstance(answer, str) else ""
    for f in sorted((f for f in _market_findings(text, history) if f["row"]), key=lambda f: -f["sentence_start"]):
        (a0, a1), (b0, b1) = f["spans"]
        base = f["sentence_start"]
        lo, hi = _like(f["tokens"][0], f["row"]["q10"]), _like(f["tokens"][1], f["row"]["q90"])
        text = text[:base + b0] + hi + text[base + b1:]
        text = text[:base + a0] + lo + text[base + a1:]
    return text


_MONTH_NUM = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_ISO_MONTH = re.compile(r"^\s*\**((?:19|20)\d{2})-(\d{2})(?:-\d{2})?\**\s*$")
_WORD_MONTH = re.compile(r"^\s*\**([A-Za-z]{3})[a-z]*\.?[\s-]+((?:19|20)\d{2})\**\s*$")
_COL_ROLE = (("point", re.compile(r"point|centre|center|median|forecast|central|\bmid", re.I)),
             ("q10", re.compile(r"q10|p10|10th|10\s*%|lower|\blow\b", re.I)),
             ("q90", re.compile(r"q90|p90|90th|90\s*%|upper|\bhigh\b", re.I)))
_ELLIPSIS = re.compile(r"^\s*(?:\.{2,}|…|-{1,3}|—)?\s*$")
_CELL_NUM = re.compile(r"^\s*\**\$?\s*(-?\d[\d,]*(?:\.\d+)?)\s*%?\**\s*$")


def _month_of(cell: str) -> str | None:
    m = _ISO_MONTH.match(cell)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = _WORD_MONTH.match(cell)
    if m and m.group(1).lower() in _MONTH_NUM:
        return f"{m.group(2)}-{_MONTH_NUM[m.group(1).lower()]:02d}"
    return None


def _pack_by_month(history: Any) -> dict[str, dict[str, float]] | None:
    """{YYYY-MM: {point, q10, q90}} of the newest single-series pack; None when a newer scenario_forecast or no pack."""
    for h in reversed(history if isinstance(history, list) else []):
        if not isinstance(h, dict):
            continue
        if isinstance(_ok_result(h, "scenario_forecast"), dict):
            return None
        res = _ok_result(h, "forecast_report")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
        dates, point, q = fc.get("future_dates"), fc.get("point"), fc.get("quantiles") or {}
        if not (isinstance(dates, list) and isinstance(point, list) and len(dates) == len(point)):
            return None
        out = {}
        for k, d in enumerate(dates):
            row = {"point": point[k]}
            for role, key in (("q10", "0.1"), ("q90", "0.9")):
                if isinstance(q.get(key), list) and len(q[key]) == len(point):
                    row[role] = q[key][k]
            out[str(d)[:7]] = {r: float(v) for r, v in row.items() if isinstance(v, (int, float))}
        return out
    return None


TABLE_REL_TOL = 0.002


def check_forecast_table(answer: str, history: Any) -> dict | None:
    """A table of forecast months in the answer must carry the delivered pack's values for those months.

    Motivation vs Logic
    Motivation (round 20261129-111603, GOLD): the answer's monthly table ran Nov 4,105, Dec 4,163, Jan 4,221 ...: the last
    observed price, then one candidate's drift path moved a month later; the delivered centre was 4,121, 4,150, 4,185. The
    cell check reads tables keyed by a name (a club, a model), so a table keyed by month was never compared with the pack.
    Logic: in each markdown table whose first column holds months (2026-11, 2026-11-01, Nov 2026), the columns named as the
    centre (point, median, forecast), the lower edge (q10, p10, lower) and the upper edge (q90, p90, upper) are read; a
    month inside the newest pack's window is compared with the pack at its printed precision or TABLE_REL_TOL (a gold
    price rounded to tens passes; a month's shift of 15 dollars does not). Two or more
    cells that differ fail. None when there is no such table, no dated pack, or a scenario_forecast is newer than the pack
    (its table is the weighted one)."""
    text = answer if isinstance(answer, str) else ""
    if "|" not in text:
        return None
    pack = _pack_by_month(history)
    if not pack:
        return None
    judged, wrong, blank = 0, [], 0
    lines = text.splitlines()
    i = 0
    while i < len(lines) - 1:
        head = lines[i]
        if head.count("|") >= 2 and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            cols = [c.strip() for c in head.strip().strip("|").split("|")]
            roles = {}
            for j, c in enumerate(cols[1:], start=1):
                role = next((r for r, rx in _COL_ROLE if rx.search(c)), None)
                if role and role not in roles.values():
                    roles[j] = role
            k = i + 2
            while k < len(lines) and lines[k].count("|") >= 2:
                cells = [c.strip() for c in lines[k].strip().strip("|").split("|")]
                month = _month_of(cells[0]) if cells else None
                if month and len(cells) > 1 and all(_ELLIPSIS.match(c) for c in cells[1:]):
                    blank += 1
                if month in pack and roles:
                    for j, role in roles.items():
                        m = _CELL_NUM.match(cells[j]) if j < len(cells) else None
                        if not m or role not in pack[month]:
                            continue
                        raw = m.group(1).replace(",", "")
                        stated, want = float(raw), pack[month][role]
                        dec = len(raw.split(".")[1]) if "." in raw else 0
                        judged += 1
                        if abs(stated - want) > max(0.5 * 10 ** -dec + 1e-9, TABLE_REL_TOL * abs(want)):
                            wrong.append(f"{month} {role} {raw} (pack {want:.4g})")
                k += 1
            i = k
            continue
        i += 1
    if blank:
        # Round 20261129-125726 (AURATE, verified): 57 of the 60 rows of the forecast table were "| 2027-03-31 | ... | ... |".
        return _check("answer_forecast_table_matches_pack", False,
                      f"{blank} rows of the answer's forecast table hold '...' instead of values. Show fewer dates (for "
                      "example every 6 or 12 months and the last step) with the pack's values in every cell")
    if not judged:
        return None
    if len(wrong) >= 2:
        return _check("answer_forecast_table_matches_pack", False,
                      f"{len(wrong)} of {judged} forecast cells in the answer's table differ from the delivered pack: "
                      + "; ".join(wrong[:5]) + ". Copy each month's centre and range from the pack's table (the delivered "
                      "forecast), not from a candidate's path or an earlier draft")
    return _check("answer_forecast_table_matches_pack", True, f"{judged} forecast cells match the delivered pack")


def check_league_signals(history: Any) -> dict | None:
    """A football season simulation rests on more than this season's goals.

    Owner review (EPL 6e19a3b6, 2026-11-27): after 11 matchdays the simulation rated Brighton the title favourite at 45 per
    cent from a +17 goal difference that was 10.9 goals ahead of its expected-goal difference, with no earlier season and no
    bookmaker prices in the fit; with two earlier seasons, xG and closing prices the same model gives Brighton 3 per cent.
    Blocks until the newest football simulation fitted earlier seasons and at least one of expected goals or market prices.
    None when no football simulation stands."""
    flat = _flatten(history)
    for h in reversed(flat):
        res = _ok_result(h, "simulate_season")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        if (full.get("sport") or res.get("sport") or "football") != "football":
            return None
        settings = full.get("settings") if isinstance(full.get("settings"), dict) else (res.get("settings") or {})
        sig = settings.get("signals") if isinstance(settings.get("signals"), dict) else {}
        hist_n = int(sig.get("history_matches") or 0)
        xg = int(sig.get("xg") or 0)
        mk = int(sig.get("market") or 0) + int(sig.get("market_fixtures") or 0)
        if hist_n > 0 and (xg > 0 or mk > 0):
            return _check("league_signals", True, f"the ratings fit {hist_n} earlier-season matches, {xg} xG pairs and "
                                                  f"{mk} priced matches beside this season's results")
        missing = ([] if hist_n else ["earlier seasons (history)"]) + \
                  ([] if (xg or mk) else ["expected goals or bookmaker prices"])
        return _check("league_signals", False,
                      "the season simulation rates the clubs from " + ("this season's goals only" if not hist_n and not
                                                                        (xg or mk) else "too few signals")
                      + f"; missing: {', '.join(missing)}. A dozen matches of goals mostly measure finishing luck. Download "
                      "football-data.co.uk/mmz4281/<YYZZ>/E0.csv for this season (it carries HxG, AxG and closing prices) "
                      "and for the two seasons before (for example 2627, 2526, 2425), call simulate_season with results set "
                      "to this season's file, history set to the earlier ones and fixtures set to a file of the remaining "
                      "matches; read 'finishing' (clubs whose goal difference runs ahead of their xG) and the backtest "
                      "against goals_only and the market before quoting any chance")
    return None


_SIGNAL_WORDS = {"xg": re.compile(r"\bx ?g\b|expected[- ]goals?", re.I),
                 "market": re.compile(r"\b(?:bookmaker|betting|closing)\s+(?:odds|prices?)\b|\bmarket\s+(?:weights?|prices?|odds)\b",
                                      re.I)}
_USED = re.compile(r"\b(?:us(?:e|es|ed|ing)|weight(?:s|ed|ing)?|fit(?:s|ted)?|blend(?:s|ed)?|combin(?:es|ed)|based on|"
                   r"draws? on|includ(?:es|ed|ing)|incorporat(?:es|ed|ing)|with)\b", re.I)
# Round 20261212-071515 (EPL 29cb3542): "994 matches with goals and bookmaker prices; 0 xG pairs" states the simulation's own count
# of none; a count of zero (or "zero") before the signal negates it as "no" does.
# Round 20261214-042728 (EPL): "xG weight: set to 0 because neither history file carries HxG/AxG." says the signal was left out;
# "weight" read as use and neither "neither" nor "set to 0" negated it, so the finish was blocked as a false claim of use.
_NOT = re.compile(r"\b(?:no|not|without|unavailable|missing|lack(?:s|ed)?|absent|could not|couldn't|none|zero|neither|nor)\b|"
                  r"\bset to (?:0|zero)\b(?![.,]\d)|"
                  r"(?<![\d.,])0\s+(?:x ?g|expected|priced|bookmaker|betting|closing|market)", re.I)
_NEG_HEADING = re.compile(r"\b(?:not|unavailable|missing|gaps?|absent|lacking|open questions?)\b", re.I)


def _claim_sentences(answer: str) -> list[str]:
    """The sentences that can claim a signal was used: every line outside a section whose heading says something is missing
    or not established. A bullet under 'What is not established' names a signal the answer does not have; it claims nothing.
    Round 20261207 (EPL 669a30a1): '- A forecast that incorporates market prices' under that heading was blocked as a
    claim of use, although the simulation counted 0 priced matches and the answer said so."""
    out, negated = [], False
    for line in answer.splitlines():
        s = line.strip()
        if not s:
            continue
        bullet = re.match(r"^(?:[-*•]|\d+[.)])\s", s)
        if not bullet and (s.startswith("#") or (len(s) <= 80 and not re.search(r"[.!?]$", s))):
            negated = bool(_NEG_HEADING.search(s))
        if negated:
            continue
        out.extend(p for p in re.split(r"(?<=[.!?])\s+", s) if p)
    return out


def check_league_claims(answer: str, history: Any) -> dict | None:
    """The answer does not say the season model used expected goals or market prices that its fit did not have.

    Live EPL (round 20261128-063203): the answer said the ratings used xG and market weights; the simulation's settings show
    0 xG pairs and 0 priced fixtures, and the files had no HxG or AxG column. Logic: a sentence that names xG (or bookmaker
    or market prices) with a word of use (uses, weighted, fitted, based on...) and no negation is a claim of use; it blocks
    when the newest football simulation counted none of that signal. None without a simulation or such a sentence."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        res = _ok_result(h, "simulate_season")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        settings = full.get("settings") if isinstance(full.get("settings"), dict) else (res.get("settings") or {})
        sig = settings.get("signals") if isinstance(settings.get("signals"), dict) else {}
        counts = {"xg": int(sig.get("xg") or 0), "market": int(sig.get("market") or 0) + int(sig.get("market_fixtures") or 0)}
        wrong = []
        for sentence in _claim_sentences(answer):
            for key, rx in _SIGNAL_WORDS.items():
                if counts[key] == 0 and rx.search(sentence) and _USED.search(sentence) and not _NOT.search(sentence):
                    wrong.append(f"{key}: \"{sentence.strip()[:140]}\"")
        if not wrong:
            return None
        return _check("league_claims_match_fit", False,
                      "the answer says the model used a signal its fit did not have (the simulation counted "
                      f"{counts['xg']} xG pairs and {counts['market']} priced matches): " + "; ".join(wrong[:3])
                      + ". Say which signals the ratings were fitted on, as the simulation's settings list them")
    return None


_ALL_CLUBS = re.compile(r"\b(?:all|every|each of the)\s+(?:\d+|twenty|eighteen|twenty-four)\s+(?:\w+\s+)?(?:clubs?|teams?)\b", re.I)
_ZERO_PCT = re.compile(r"(?<![\d.])0(?:\.0+)?\s?(?:%|per ?cent)", re.I)
_CHANCE_WORDS = {"relegation": re.compile(r"\brelegat\w*", re.I), "title": re.compile(r"\btitle\b", re.I),
                 "top_places": re.compile(r"\btop[- ]?(?:four|4|places?)\b", re.I)}


def check_league_chances_stated(answer: str, history: Any) -> dict | None:
    """The answer does not say every club has a zero chance of an outcome that the season simulation spreads across the clubs.

    Live EPL (round 20261204-090648, finished done_verified): "All 20 clubs have relegation probability 0.0% in this simulation",
    beside Manchester United 19th in the table; the simulation's own per-club relegation chances summed to about 3 (Coventry 0.47,
    Hull 0.15, 0.74 for the worst) and no check read prose. Logic: a sentence that says all N clubs have 0 per cent and names
    the title, top four or relegation blocks when the newest football simulation's chances for that outcome sum above 0.5 (they
    sum to about 1, 4 and 3). None without a simulation or such a sentence."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        res = _ok_result(h, "simulate_season")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        teams = full.get("teams") if isinstance(full.get("teams"), list) else res.get("teams")
        if not isinstance(teams, list) or not teams:
            return None
        sums = {k: sum(float(t[k]) for t in teams if isinstance(t, dict) and isinstance(t.get(k), (int, float))) for k in _CHANCE_WORDS}
        wrong = []
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", answer):
            if not (_ALL_CLUBS.search(sentence) and _ZERO_PCT.search(sentence)):
                continue
            for key, rx in _CHANCE_WORDS.items():
                if rx.search(sentence) and sums[key] > 0.5:
                    wrong.append(f"{key} (the simulation's chances sum to {sums[key]:.2f}): \"{sentence.strip()[:140]}\"")
        if not wrong:
            return None
        return _check("league_chances_match_sim", False,
                      "the answer gives every club a zero chance of an outcome the simulation spreads across the clubs: "
                      + "; ".join(wrong[:3]) + ". Read the per-club chances the simulation printed (its teams table) and quote them, "
                      "or leave the sentence out")
    return None


# Calls whose result can show a driver measured against the target, and the code words of a measurement in a cell.
_TEST_TOOLS = ("control_lab", "backtest_series", "panel_backtest", "build_drivers", "timesfm_forecast", "forecast_report",
               "simulate_season")
_TEST_CODE = re.compile(r"grangercausality|\bcorr\(|corrcoef|\bccf\(|\bOLS\(|\bols\(|LinearRegression|\bRidge\(|"
                        r"\bLasso|\bVAR\(|\bARDL|SARIMAX\(.*exog|statsmodels\.api|\.fit\(\).*params|elasticit|"
                        r"lead_lag|lagged|shift\(-?\d+\).*corr|\bbeta\b", re.I | re.S)
_SELF = ("driver_map", "scenario_forecast", "notes", "board", "read_observation")


def _norm(text: str) -> str:
    t = text.strip().lower()
    t = re.sub(r"^https?://", "", t)
    t = re.sub(r"^www\.", "", t)
    return t.rstrip("/")


def _call_text(h: dict) -> str:
    body = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
    raw = json.dumps(h.get("args") or {}, default=str) + " " + json.dumps(body, default=str)
    return raw.lower().replace("\\/", "/").replace("https://", "").replace("http://", "").replace("www.", "")


def _is_test(h: dict) -> bool:
    tool = h.get("tool")
    args = h.get("args") if isinstance(h.get("args"), dict) else {}
    if tool in ("build_drivers", "simulate_season", "panel_backtest"):
        return True
    if tool in _TEST_TOOLS:
        return contracts._signal_searched([h])
    return tool == "sandbox_python" and bool(_TEST_CODE.search(str(args.get("code") or "")))


def _traced(evidence: str, texts: list[str]) -> bool:
    """True when the evidence, or one of its parts of six characters or more, appears in one of the calls' texts."""
    parts = [_norm(evidence)] + [_norm(p) for p in re.split(r"[\s,;|]+", evidence)]
    parts = [p for p in dict.fromkeys(parts) if len(p) >= 6]
    return any(p in t for p in parts for t in texts)


def _outright_read(flat: list[dict], calls: list[dict], texts: list[str]) -> bool:
    """True when the season simulation was given outright title odds and the page they came from was read by another call.

    Round 20261202-112638 (EPL): Polymarket's title prices (Arsenal 1.34 and the rest) went into simulate_season with their source
    address, and the check counted no benchmark because that market was thin. Outright odds a page printed are a market's view of the
    target; the simulation's own record of them is not the page, so another call must hold the address."""
    for h in flat:
        a = h.get("args") if isinstance(h, dict) else None
        if _ok_result(h, "simulate_season") is None or not isinstance(a, dict):
            continue
        odds, source = a.get("outright"), str(a.get("outright_source") or "")
        if isinstance(odds, dict) and any(isinstance(v, dict) and v for v in odds.values()) and len(source) >= 12:
            others = [t for c, t in zip(calls, texts) if c.get("tool") != "simulate_season"]
            if _traced(source, others):
                return True
    return False


def _liquid_market_read(flat: list[dict]) -> bool:
    """True when a prediction_markets call returned an event with a liquid (not thin), coherent market: the market's own
    pricing of the target's decision, recession or title race, which counts as a market benchmark (Mission 11, round
    20261130-213422 EPL: the check asked for bookmaker outright odds that no keyless page gives).

    Round 20261203-004721 (EPL): Polymarket's title market (Arsenal 74.5 %, volume 27 million, outcomes summing to 1.012) was read
    in full and the check still asked for a benchmark, because the stored result is the compact form the model sees (markets
    written as "Arsenal: 74.5%", a "(thin)" tag, no `coherent` flag) and this read only the raw form (markets as dicts), which is
    kept beside it as `full`. Both forms are read now; the compact form is coherent when its outcomes sum within 0.12 of 1."""
    for h in flat:
        if _ok_result(h, "prediction_markets") is None:
            continue
        for r in (h.get("full"), h.get("result")):
            for e in (r.get("events") if isinstance(r, dict) else None) or []:
                if not isinstance(e, dict):
                    continue
                total = e.get("outcomes_sum")
                coherent = e.get("coherent", True) and not (isinstance(total, (int, float)) and abs(total - 1) > 0.12
                                                            and e.get("exclusive", True))
                liquid = any((isinstance(m, dict) and not m.get("thin"))
                             or (isinstance(m, str) and m.strip() and "(thin)" not in m) for m in e.get("markets") or [])
                if coherent and liquid:
                    return True
    return False


def _scenario_skeleton(flat: list[dict]) -> str:
    """The scenario_forecast call the driver map's recorded scenarios already describe, written out for the planner.

    Motivation (live round 20261130-204224, SPX): the lead recorded three scenarios in the driver map (a recession at a model
    probability, a Fed surprise, a tariff truce) and finished four times without running scenario_forecast; the check named
    "scenarios applied 0 of 2" among five gaps and the lead answered the others. Logic: with a delivered pack and recorded
    scenarios, the missing item carries the call to make, each scenario with its probability, label and evidence, and the
    one field only the lead can fill, a shift it can trace. Empty without a pack or recorded scenarios."""
    pack = next((h.get("result", {}).get("run_id") for h in reversed(flat)
                 if isinstance(_ok_result(h, "forecast_report"), dict) and isinstance(h["result"].get("run_id"), str)), None)
    rec = None
    for h in reversed(flat):
        a = h.get("args") if h.get("tool") == "driver_map" and isinstance(h.get("args"), dict) and not h.get("error") else None
        if a and a.get("action") == "record" and isinstance(a.get("scenarios"), list) and a["scenarios"]:
            rec = a["scenarios"]
            break
    if not pack or not rec:
        return ""
    rows = []
    for x in rec[:6]:
        if not isinstance(x, dict) or not isinstance(x.get("probability"), (int, float)):
            continue
        rows.append({"name": str(x.get("name"))[:60], "probability": x["probability"],
                     "probability_source": x.get("probability_source") or "judgement",
                     "evidence": str(x.get("evidence"))[:60], "shift_pct": None})
    if not rows:
        return ""
    # Mission 20: the suggested call carries judgement probabilities already within the caps, so it is not refused for them.
    from prophet_agent.forecast import scenarios as sc
    fitted = sc.fitted_probabilities(rows)
    for r, f in zip(rows, fitted or []):
        r["probability"] = f
    return (". Next call, with your own shift for each: scenario_forecast " + json.dumps({"pack": pack, "scenarios": rows})
            + " (shift_pct is a signed number, per cent of the base median, for example -8, each read from a tool output; "
            "probabilities together at most 0.5, judgement ones at most 0.10 each and 0.25 together)")


def _finding_traced(evidence: str, texts: list[str], history: Any) -> bool:
    """A driver finding's evidence traces to this mission: its text is in a call's output, it cites a step or sub-agent whose
    successful calls are in the history ("sub-agent a1, step 5", "web_fetch step 71"), or it names a source id a call read (S2).

    Round 20261211-090251 (AURATE 6f74807d): the lead cited its researchers as "sub-agent a1, step 5" in eleven driver_map
    records and every one was refused, because this trace read only text while scenario_forecast already took a cited step or
    sub-agent. The lead re-fetched pages that answered 403, the run stalled, and an answer the evaluator had passed stayed
    partial. One predicate serves the refusal and driver_state, so a finding the call accepts is one the check counts."""
    return (_traced(evidence, texts) or bool(_cited_calls(evidence, history if isinstance(history, list) else []))
            or _cites_read_source(evidence, texts))


def driver_state(history: Any, goal: str = "", domain: str | None = None) -> dict:
    """What a mission has traced to its driver families: the driver_map findings whose evidence a successful call of this
    mission printed, the scans and data readings, and the families researched and tested. Shared by the fundamentals check
    and the harness, which sends a researcher to a dimension that is still uncovered (Mission 19, SPX 1648cba0: fiscal policy
    was never researched and the mission ended partial). Read from the stored history only, so a replay sees the same state."""
    from prophet_agent.research import driver_families as dfam
    from prophet_agent.tools.fundamentals_tool import _benchmarks, _findings
    flat = _flatten(history)
    domain = domain or dfam.detect(goal or "")
    calls = [h for h in flat if h.get("kind") == "tool" and h.get("tool") not in _SELF
             and _ok_result(h, str(h.get("tool"))) is not None]
    texts = [_call_text(h) for h in calls]
    test_texts = [t for h, t in zip(calls, texts) if _is_test(h)]
    findings: dict[tuple, dict] = {}
    benches: dict[str, dict] = {}
    for h in flat:
        if _ok_result(h, "driver_map") is None or not isinstance(h.get("args"), dict):
            continue
        a = h["args"]
        if a.get("action") != "record":
            continue
        dom = a.get("domain") if a.get("domain") in dfam.DOMAINS else dfam.detect(str(a.get("target") or goal))
        try:
            # A record call keeps its valid items when others are refused (round 20261209-072935); the stored arguments may
            # still hold the refused ones, so they are read the same way here.
            for f in _findings(a.get("findings"), dom, []):
                findings[(f["family"], f["signal"].lower())] = f
            for b in _benchmarks(a.get("benchmarks"), []):
                benches[b["source"].lower()] = b
        except ValueError:
            continue
    untraced = [f"{f['family']}: {f['evidence'][:60]}" for f in findings.values()
                if not _finding_traced(f["evidence"], texts, history)]
    # Mission 19 (AURATE 368e2665: five of fourteen "researched" families were recorded as not retrieved): a record whose signal
    # says it was not retrieved, blocked or unavailable is a gap the answer names, not research.
    good = [f for f in findings.values()
            if _finding_traced(f["evidence"], texts, history) and not driver_quality.is_empty_finding(f)]
    # driver_scan rows are tested by construction (each one is a control-lab run of the driver against the target), and a
    # market_benchmark result is a market-implied benchmark read from its source (owner decision 2026-11-28: the harness runs
    # both, so their results count without a hand-written driver_map record).
    scanned = _scanned_families(flat)
    read = _read_families(flat, domain)
    researched = sorted({f["family"] for f in good} | scanned | read)
    tested = sorted({f["family"] for f in good if f["kind"] == "tested" and _traced(f["evidence"], test_texts)} | scanned)
    return {"domain": domain, "flat": flat, "calls": calls, "texts": texts, "test_texts": test_texts,
            "findings": findings, "benches": benches, "untraced": untraced, "good": good, "scanned": scanned,
            "read": read, "researched": researched, "tested": tested}


def check_fundamentals(history: Any, goal: str = "") -> dict | None:
    """The forecast accounts for the fundamentals that drive the target, each traced to a call in the mission.

    Owner review (2026-11-27): "the predictions on most missions haven't accounted for other fundamental factors, such as
    political and geopolitical, economical, and other factors that could drive the final decision". Logic: the goal's domain
    (research.driver_families) sets the minimum: driver families researched, families tested against the target, an
    official or market benchmark, and scenarios applied with scenario_forecast. Findings come from driver_map record calls
    (their arguments, newest per family and signal). A finding counts only when its evidence (URL, file or run id) appears
    in a successful call of this mission; a tested finding only when that call measured a driver against the target
    (covariates scored, a driver file built, a regression or lead-lag cell, or a season fitted on its signals). Blocks with
    what is missing and the uncovered families' queries. None when no prediction stands."""
    from prophet_agent.research import driver_families as dfam
    flat = _flatten(history)
    if not any(_ok_result(h, t) is not None for h in flat for t in PREDICTION_TOOLS):
        return None
    domain = dfam.detect(goal or "")
    minimum = dfam.DOMAINS[domain]["minimum"]
    st = driver_state(history, goal, domain)
    calls, texts, test_texts = st["calls"], st["texts"], st["test_texts"]
    findings, benches, good = st["findings"], st["benches"], st["good"]
    untraced, scanned, read = st["untraced"], st["scanned"], st["read"]
    researched, tested = st["researched"], st["tested"]
    end = data_end(history)
    bench_status = {k: trace_benchmark(b, history, end)["status"] for k, b in benches.items()}
    dropped_bench = [f"{b['source'][:40]} {b['value'][:30]} ({bench_status[k].replace('_', ' ')})"
                     for k, b in benches.items() if bench_status[k] in ("value_not_found", "older_than_data")]
    n_bench = sum(1 for k, b in benches.items() if bench_status[k] in ("traced", "traced_elsewhere")
                  or (bench_status[k] == "no_value" and _traced(b["evidence"], texts))) + \
        sum(1 for f in good if f["kind"] == "benchmark") + \
        (1 if any(_ok_result(h, "market_benchmark") is not None and isinstance(h.get("args"), dict)
                  and h["args"].get("kind") == BENCHMARK_KIND.get(domain) for h in flat) else 0) + \
        (1 if domain in OUTLOOK_DOMAINS and any(isinstance(_ok_result(h, "official_outlook"), dict) for h in flat) else 0) + \
        (1 if _liquid_market_read(flat) else 0) + \
        (1 if domain == "sports_league" and _outright_read(flat, calls, texts) else 0)
    applied = 0
    for h in flat:
        if isinstance(_ok_result(h, "scenario_forecast"), dict) and isinstance(h.get("args"), dict):
            applied = max(applied, len(h["args"].get("scenarios") or []))
    missing = []
    if not findings:
        missing.append("no driver map: call driver_map action plan with the target, work through its families, then "
                       "driver_map action record with each finding and its evidence")
    if len(researched) < minimum["researched"]:
        missing.append(f"driver families researched with traced evidence: {len(researched)} of {minimum['researched']}")
    if len(tested) < minimum["tested"]:
        missing.append(f"families tested against the target: {len(tested)} of {minimum['tested']} (score the driver "
                       "series as covariates with control_lab with_covariates or backtest_series, or a lead-lag or "
                       "regression cell, and give that call's run id as the evidence)")
    missing.extend(driver_quality.depth_gaps(domain, driver_quality.quantified_families(good, scanned, read), researched))
    gaps = dfam.dimension_gaps(domain, researched)
    if gaps and domain == "sports_league":
        missing.append("driver families with no traced research: " + "; ".join(dim for dim, _fams in gaps)
                       + ". Research each, say how it acts on the target and through what channel, and record it in driver_map")
    elif gaps:
        missing.append("driver dimensions with no traced research: " + "; ".join(
            f"{dim} (one of {', '.join(fams)})" for dim, fams in gaps)
            + ". A forecast moves on political, geopolitical, industrial and social drivers too, not only the economic ones: "
            "research each, say how it acts on the target and through what channel, and record it in driver_map")
    if n_bench < minimum["benchmarks"]:
        missing.append("an official or market benchmark forecast of the target, with its value and the URL it was read "
                       "from (" + "; ".join(dfam.DOMAINS[domain]["benchmarks"][:2]) + ")")
    if applied < minimum["scenarios"]:
        missing.append(f"scenarios applied to the forecast: {applied} of {minimum['scenarios']} (state the political, "
                       "policy and geopolitical risks with a probability and a shift, and run scenario_forecast on the "
                       "pack)" + _scenario_skeleton(flat))
    if not missing:
        dims = sorted({dfam.dimension_of(k) for k in researched})
        return _check("fundamentals_covered", True,
                      f"{len(researched)} driver families researched across {', '.join(dims) or 'no tagged dimension'}, {len(tested)} tested, {n_bench} benchmarks, "
                      f"{applied} scenarios applied ({domain})", FUNDAMENTALS_SEVERITY)
    plan = dfam.plan(goal or "", domain)
    gap_keys = {k for _d, fams in dfam.dimension_gaps(domain, researched) for k in fams}
    todo = sorted([f for f in plan["families"] if f["family"] not in researched],
                  key=lambda f: f["family"] not in gap_keys)[:5]      # the uncovered dimensions first
    hint = "; ".join(f"{f['family']} ({f['data'][0]}; search '{f['queries'][0]}')" for f in todo if f["data"] and f["queries"])
    detail = (f"the forecast does not yet account for the fundamentals that drive it ({domain}). Missing: "
              + "; ".join(missing) + ". " + (f"Families not covered yet: {hint}. " if hint else "")
              + (f"Evidence not found in any call of this mission (dropped): {', '.join(untraced[:4])}. " if untraced else "")
              + (f"Benchmarks not counted: {'; '.join(dropped_bench[:4])}. " if dropped_bench else "")
              + "Search broadly (research lanes per family), then measure, then record.")
    return _check("fundamentals_covered", False, detail, FUNDAMENTALS_SEVERITY)


# The market_benchmark kind that benchmarks a target of each domain (a VIX range is the S&P 500's, GVZ is gold's).
BENCHMARK_KIND = {"policy_rate": "au_cash_rate", "equity_index": "vix", "precious_metal": "gvz"}
# Domains whose official projection (official_outlook, the IMF WEO) is a benchmark read from its source by construction.
OUTLOOK_DOMAINS = ("labour_market", "policy_rate")


def _read_families(flat: list[dict], domain: str) -> set[str]:
    """Families a data tool read from its source by construction. Round 20261129-232627 (SPX): the valuation family was
    listed as missing while no current CAPE was in reach; official_series now reads it from Shiller's file, dated, so a
    current (not stale) reading covers the family as researched (it is not a test against the target)."""
    out: set[str] = set()
    # Round 20261206-233057 (GOLD): risk_regime had read the Caldara-Iacoviello geopolitical risk index with its ten-year
    # percentile, and the geopolitical dimension was still listed as having no traced research while two lanes failed on bot
    # checks. A dated reading of that index is the family's own first data hint, so it counts as read, like a driver_scan row
    # counts as tested; it is not a test against the target.
    from prophet_agent.research import driver_families as dfam
    if any(f["key"] == "geopolitics" for f in dfam.DOMAINS.get(domain, {}).get("families", [])):
        for h in flat:
            res = _ok_result(h, "risk_regime")
            full = h.get("full") if isinstance(h.get("full"), dict) else res
            rows = (full.get("indices") if isinstance(full, dict) else None) or (res.get("indices") if isinstance(res, dict) else None) or []
            if any(isinstance(r, dict) and str(r.get("index", "")).startswith("gpr") and r.get("month") and r.get("value") is not None
                   for r in rows):
                out.add("geopolitics")
    # Mission 19 (AURATE 368e2665 read Australia's policy uncertainty at the 90th percentile of ten years and wrote no political driver
    # from it): a dated reading of an economic policy uncertainty index is the political dimension's first data hint, like the GPR
    # reading is the geopolitical one. Read by construction, not a test against the target.
    for h in flat if domain != "sports_league" else []:
        res = _ok_result(h, "risk_regime")
        full = h.get("full") if isinstance(h.get("full"), dict) else res
        rows = (full.get("indices") if isinstance(full, dict) else None) or (res.get("indices") if isinstance(res, dict) else None) or []
        if any(isinstance(r, dict) and str(r.get("index", "")).startswith("epu") and r.get("month") and r.get("value") is not None
               for r in rows):
            out.add("policy_uncertainty")
    if domain == "equity_index":
        for h in flat:
            res = _ok_result(h, "official_series")
            if not isinstance(res, dict):
                continue
            full = h.get("full") if isinstance(h.get("full"), dict) else res
            v = full.get("valuation") if isinstance(full, dict) else None
            if isinstance(v, dict) and v.get("cape") is not None and not v.get("stale"):
                out.add("valuation")
    elif domain == "sports_league":
        # Round 20261202-112638 (EPL): the simulation had fitted three earlier seasons, weighted by bookmaker prices and played the
        # remaining fixtures, and the check still asked for four researched families, found three and ended the mission partial
        # while two research lanes failed. What the season simulation was fitted on counts as read by construction, the way a
        # driver_scan row counts as tested: earlier seasons, the market's prices, and the remaining fixtures.
        for h in flat:
            if _ok_result(h, "simulate_season") is None or not isinstance(h.get("args"), dict):
                continue
            a = h["args"]
            if isinstance(a.get("history"), list) and len([x for x in a["history"] if x]) >= 2:
                out.add("multi_season_strength")
            if a.get("fixtures"):
                out.add("fixture_load")
            if (isinstance(a.get("market_weight"), (int, float)) and a["market_weight"] > 0) or a.get("outright"):
                out.add("market_prices")
            # Round 20261204-123516 (EPL): "no adjustment for injuries". The tool now reads the game's public player statuses and
            # shifts the clubs with players out; a run that applied at least one such shift measured the availability family.
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            res = _ok_result(h, "simulate_season")
            for src in (res, full):
                av = src.get("auto_availability") if isinstance(src, dict) else None
                if isinstance(av, dict) and isinstance(av.get("applied"), int) and av["applied"] > 0:
                    out.add("availability")
    return out


def _scanned_families(flat: list[dict]) -> set[str]:
    """The driver families a successful driver_scan scored against the target."""
    out: set[str] = set()
    for h in flat:
        res = _ok_result(h, "driver_scan")
        if not isinstance(res, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else {}
        rows = res.get("scored") or full.get("drivers") or []
        out |= {str(r["family"]) for r in rows if isinstance(r, dict) and r.get("family")}
    return out


# ---------------------------------------------------------------------------------------------- newest published level
# The target's words per domain, the verbs of a level that has been set or released, and words of a forecast (skipped).
_LEVEL_TARGET = {
    "policy_rate": re.compile(r"\b(?:cash|policy|official cash|bank|refinancing|federal funds|fed funds|repo|base|"
                              r"benchmark|interest) rate\b|\bOCR\b", re.I),
    "labour_market": re.compile(r"\b(?:unemployment|jobless) rate\b", re.I),
}
_LEVEL_SET = re.compile(r"\b(?:rais\w*|lift\w*|hik\w*|increas\w*|push\w*|cut|cuts|cutting|lower\w*|reduc\w*|rose|fell|"
                        r"climb\w*|jump\w*|eas\w*|dropp?\w*|ticked (?:up|down)|edged (?:up|down))\b[^.%\n]{0,90}?"
                        r"\bto (?:an? )?(?:[\w-]+[ -])?(?:high|low)?\s?(?:of )?(?P<v>\d{1,2}(?:\.\d{1,2})?)\s*(?:per ?cent|%)"
                        r"|\b(?:held|kept|steady|unchanged|remain\w*)\b[^.%\n]{0,60}?\bat (?P<w>\d{1,2}(?:\.\d{1,2})?)\s*"
                        r"(?:per ?cent|%)", re.I)
_LEVEL_FUTURE = re.compile(r"\b(?:expect\w*|forecast\w*|predict\w*|project\w*|will|would|could|may|might|likely|"
                           r"should|tip\w*|bet\w*|price[sd]? in|anticipat\w*|see[sn]?|if)\b", re.I)
_LEVEL_SUBGROUP = re.compile(r"\byouth|urban|rural|women|men\b|female|male|underemployment|participation", re.I)
LEVEL_SEVERITY = {"policy_rate": "block", "labour_market": "warn"}
# Round 20261203-023953 (AURATE): "Indonesia had previously increased its interest rate by +25bps to 6.00%", in an article about South
# Korea's exports, was read as the newest level of Australia's cash rate and held the finish. A sentence that names an economy the goal
# does not name is about that economy's rate, not the target's.
_ECONOMIES = ("australia|new zealand|united states|america|canada|mexico|brazil|argentina|chile|colombia|peru|united kingdom|"
              "britain|england|euro area|eurozone|germany|france|italy|spain|netherlands|sweden|norway|denmark|switzerland|poland|"
              "hungary|czech|turkey|russia|ukraine|south africa|nigeria|egypt|israel|saudi|india|pakistan|bangladesh|sri lanka|china|"
              "hong kong|taiwan|japan|south korea|korea|indonesia|malaysia|singapore|thailand|vietnam|philippines|cambodia")
_ADJECTIVES = {"australia": "australian", "indonesia": "indonesian", "china": "chinese", "japan": "japanese", "india": "indian",
               "canada": "canadian", "mexico": "mexican", "brazil": "brazilian", "korea": "korean", "vietnam": "vietnamese",
               "thailand": "thai", "turkey": "turkish", "russia": "russian", "britain": "british", "germany": "german"}
_ECONOMY = re.compile(rf"\b(?:{_ECONOMIES}|{'|'.join(_ADJECTIVES.values())})\b|\bu\.s\.", re.I)
_US_RATE_TARGET = re.compile(
    r"\b(?:federal funds|fed funds)\s+rates?\b|"
    r"\b(?:u\.s\.|us|united states|america|american|fed|federal reserve)(?:['’]s)?\s+"
    r"(?:(?:policy|interest|cash|target|funds)\s+)?rates?\b|"
    r"\b(?:policy|interest|cash|target|funds)\s+rates?\s+(?:of\s+)?(?:the\s+)?"
    r"(?:u\.s\.|us|united states|fed|federal reserve)\b", re.I)


def _names_another_economy(sentence: str, goal: str) -> bool:
    """Whether the sentence names an economy that the goal does not."""
    wanted = (goal or "").lower()
    # "Federal funds rate" is specific to the United States even when the source omits "U.S." or "Fed". Round
    # 20261206-040201 (AURATE): a dated note about the effective federal funds rate was mistaken for an RBA observation.
    if re.search(r"\bfederal funds rate\b", sentence, re.I) and not _US_RATE_TARGET.search(wanted):
        return True
    for m in _ECONOMY.finditer(sentence):
        word = m.group(0).lower()
        stem = next((k for k, a in _ADJECTIVES.items() if a == word), word)
        home = (stem == "australia" and "rba" in wanted) or (
            stem in ("u.s.", "united states", "america") and re.search(r"\b(?:us|u\.s\.|fed|federal)\b", wanted))
        if stem not in wanted and word not in wanted and not home:
            return True
    return False


def _dated_texts(x: Any, out: list[tuple[str, str, str]], depth: int = 0) -> None:
    """(date, url, text) for every dated source in a research result: a dict with a date and passages or a text."""
    if depth > 6:
        return
    if isinstance(x, dict):
        date = x.get("date") or x.get("published")
        texts = [p.get("text") for p in x.get("passages") or [] if isinstance(p, dict)] + [x.get("text")]
        if isinstance(date, str) and re.match(r"\d{4}-\d{2}-\d{2}", date):
            for t in texts:
                if isinstance(t, str) and t:
                    out.append((date[:10], str(x.get("final_url") or x.get("url") or ""), t))
        for v in x.values():
            if isinstance(v, (dict, list)):
                _dated_texts(v, out, depth + 1)
    elif isinstance(x, list):
        for v in x[:200]:
            _dated_texts(v, out, depth + 1)


_MONTH_NUMBER = {m: i + 1 for i, m in enumerate("january february march april may june july august september october november december".split())}
_MONTH_NAME = re.compile(r"\b(" + "|".join(_MONTH_NUMBER) + r")\b(?:\s+(?:\d{1,2},?\s+)?(20\d\d))?", re.I)


def _names_only_earlier_months(sentence: str, page_date: str, end: str) -> bool:
    """Whether every month the sentence names, read as the latest such month on or before the page's date (or the year it states), is
    no later than the series' last month. Round 20261204-093648 (AURATE): a page dated 2026-12-03 said the RBA "held the cash rate at
    3.60 percent in its September meeting"; that is the level in September, which a series running to 2026-11-30 already covers, and it
    held the finish. A sentence that names no month is read as before."""
    try:
        py, pm = int(page_date[:4]), int(page_date[5:7])
        ey, em = int(end[:4]), int(end[5:7])
    except (ValueError, IndexError):
        return False
    named = [(mm.group(1).lower(), mm.group(2)) for mm in _MONTH_NAME.finditer(sentence)]
    if not named:
        return False
    for name, year in named:
        month = _MONTH_NUMBER[name]
        y = int(year) if year else (py if month <= pm else py - 1)
        if (y, month) >= (ey, em):
            return False
    return True


def newest_levels(history: Any, domain: str, after: str, goal: str = "") -> list[dict]:
    """Levels of the target that sources dated after ``after`` report as set or released (not forecast), newest first:
    {value, date, url, quote}."""
    target = _LEVEL_TARGET.get(domain)
    if target is None:
        return []
    found: list[dict] = []
    for h in _flatten(history):
        if h.get("kind") != "tool" or h.get("tool") not in contracts.RESEARCH_TOOLS:
            continue
        rows: list[tuple[str, str, str]] = []
        _dated_texts(h.get("full") if isinstance(h.get("full"), dict) else h.get("result"), rows)
        for date, url, text in rows:
            if date <= after:
                continue
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
                if not target.search(sentence) or _LEVEL_FUTURE.search(sentence) or _LEVEL_SUBGROUP.search(sentence):
                    continue
                if _names_another_economy(sentence, goal) or _names_only_earlier_months(sentence, date, after):
                    continue
                m = _LEVEL_SET.search(sentence)
                if m:
                    found.append({"value": float(m.group("v") or m.group("w")), "date": date, "url": url,
                                  "quote": sentence.strip()[:200]})
    uniq = {(f["value"], f["url"]): f for f in found}
    return sorted(uniq.values(), key=lambda f: f["date"], reverse=True)


def check_newest_level(history: Any, goal: str = "") -> dict | None:
    """The forecast starts from a level published after its data ends.

    Panel round 22 (AURATE, 2026-11-27): the series ended at 4.60% on 2026-10-31 and the forecast held 4.60% for five years,
    while sources the mission itself fetched, dated 24 and 26 November, said the RBA "lifted the cash rate to an 18-year
    high of 4.85 per cent" earlier in the month. Logic: for a policy rate or an unemployment rate, sentences in research
    sources dated after the series' last observation that report the target set or released at a level (a decision or a
    release verb with "to X per cent", or "held at X per cent"; sentences of expectation or forecast are skipped) give the
    newest level, the one most sources agree on and then the newest. When it differs from the last observation and the
    forecast's first step is not near it, the finish is held (a policy rate) or warned (an unemployment rate, where a
    subgroup or a different adjustment can read differently). None when no single-series forecast or no newer level."""
    from prophet_agent.research import driver_families as dfam
    domain = dfam.detect(goal or "")
    if domain not in _LEVEL_TARGET:
        return None
    fc = None
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            fc = full.get("forecast") if isinstance(full, dict) else None
            break
    if not isinstance(fc, dict) or not isinstance(fc.get("last_observed"), dict) or not fc.get("point"):
        return None
    last = fc["last_observed"]
    try:
        end, last_v, first = str(last["date"])[:10], float(last["value"]), float(fc["point"][0])
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    levels = newest_levels(history, domain, end, goal)
    if not levels:
        return None
    counts: dict[float, int] = {}
    for f in levels:
        counts[f["value"]] = counts.get(f["value"], 0) + 1
    best = max(counts, key=lambda v: (counts[v], max(f["date"] for f in levels if f["value"] == v)))
    src = next(f for f in levels if f["value"] == best)
    tol = 0.05 if domain == "policy_rate" else 0.15
    if abs(best - last_v) <= tol:
        return None
    if abs(first - best) <= max(tol, 0.5 * abs(best - last_v)):
        return _check("newest_level_used", True, f"the forecast starts near {best:g}, the level published on {src['date']}",
                      LEVEL_SEVERITY[domain])
    return _check("newest_level_used", False,
                  f"a source dated {src['date']} ({src['url'][:90]}) reports the level at {best:g}: \"{src['quote'][:160]}\". "
                  f"The series ends at {last_v:g} on {end} and the forecast's first step is {first:g}. Add the new level to "
                  "the series as an observation at its date (the month it took effect), forecast again from it, and say in "
                  "the answer where the level came from. If the source is wrong or about another measure, say why in the "
                  "answer", LEVEL_SEVERITY[domain])


# -------------------------------------------------------------------------------------------------------- band width
BAND_NARROW, BAND_WIDE = 0.35, 2.5     # delivered 10-90 width as a share of the series' own h-step change spread
BAND_SEVERITY = "warn"                 # measured on the first live rounds before it blocks (owner choice, 2026-11-27)
_PRICE_DOMAINS = ("precious_metal", "equity_index", "commodity", "currency", "housing", "crypto", "single_stock")


def _pack_input(run_id: Any) -> dict | None:
    from prophet_agent.sandbox.runner import SANDBOX_ROOT
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        return None
    try:
        return json.loads((SANDBOX_ROOT / run_id / "data" / "input.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def change_spread(history: list[float], dates: list[str] | None, h: int, log: bool, years: float = 25.0) -> float | None:
    """The 10-90 spread of the series' own h-step changes (log changes for a price) over origins in the last ``years``,
    or None with fewer than 12 origins."""
    import math
    y = [float(v) for v in history]
    if log and any(v <= 0 for v in y):
        return None
    start = 0
    if dates and len(dates) == len(y):
        try:
            import datetime as dt
            last = dt.date.fromisoformat(str(dates[-1])[:10])
            cut = last.replace(year=last.year - int(years))
            start = next((i for i, d in enumerate(dates) if dt.date.fromisoformat(str(d)[:10]) >= cut), 0)
        except ValueError:
            start = 0
    ch = [(math.log(y[t + h] / y[t]) if log else y[t + h] - y[t]) for t in range(start, len(y) - h)]
    if len(ch) < 12:
        return None
    ch.sort()
    q = lambda p: ch[min(len(ch) - 1, max(0, int(round(p * (len(ch) - 1)))))]
    return q(0.9) - q(0.1)


def check_band_width(history: Any, goal: str = "") -> dict | None:
    """The delivered end-of-horizon range is neither far narrower nor far wider than the series has moved over the horizon.

    Round 22 audit (2026-11-27): ranges were taken on trust. A band far narrower than the series' own h-step moves claims a
    certainty its history never showed; one far wider says little. Logic: the 10-90 width at the last step of the delivered
    forecast (a scenario_forecast's if one was built) against the 10-90 spread of the series' own changes over the same
    number of steps, from origins in the last 25 years (log changes for a price). Outside BAND_NARROW to BAND_WIDE times
    that spread it is flagged with both figures. None without a single-series pack and its stored history."""
    from prophet_agent.research import driver_families as dfam
    band = _delivered_band(history)
    if band is None:
        return None
    run_id = None
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            run_id = full.get("run_id") if isinstance(full, dict) else None
            break
    d = _pack_input(run_id)
    if not d or not isinstance(d.get("history"), list) or not isinstance(d.get("point"), list) or not d["point"]:
        return None
    h_steps = len(d["point"])
    log = dfam.detect(goal or "") in _PRICE_DOMAINS
    spread = change_spread(d["history"], d.get("dates"), h_steps, log)
    lo, hi = band
    if spread is None or spread <= 0 or (log and lo <= 0):
        return None
    import math
    width = math.log(hi / lo) if log else hi - lo
    ratio = width / spread
    unit = "log points" if log else "units"
    facts = (f"the delivered 10 to 90 range at the last step is {lo:.4g} to {hi:.4g} (width {width:.3g} {unit}); the "
             f"series' own {h_steps}-step changes over the last 25 years span {spread:.3g} {unit} between their 10th and "
             f"90th percentiles (ratio {ratio:.2f})")
    if ratio < BAND_NARROW:
        return _check("band_width_sane", False, facts + ". The range is far narrower than the series has moved over this "
                      "horizon: check the interval calibration on rolling origins, widen the band (forecast_report "
                      "interval calibration, or scenarios with their own uncertainty), or say why this period is calmer",
                      BAND_SEVERITY)
    if ratio > BAND_WIDE:
        return _check("band_width_sane", False, facts + ". The range is far wider than the series has moved over this "
                      "horizon: check the band was not stretched by an outlier period or a wrong scale, and narrow it with "
                      "calibration on rolling origins or tested drivers", BAND_SEVERITY)
    return _check("band_width_sane", True, facts, BAND_SEVERITY)


MARKET_NARROW = 0.6      # delivered 10-90 log width as a share of the options-implied width at the same horizon


def _horizon_months(history: Any) -> float | None:
    """Months from the last observation to the last forecast date of the newest single-series pack, or None."""
    import datetime as dt
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
            last = (fc.get("last_observed") or {}).get("date") if isinstance(fc.get("last_observed"), dict) else None
            fut = fc.get("future_dates") or []
            try:
                days = (dt.date.fromisoformat(str(fut[-1])[:10]) - dt.date.fromisoformat(str(last)[:10])).days
            except (IndexError, TypeError, ValueError):
                return None
            return days / 30.4375 if days > 0 else None
    return None


_GRAIN_MONTHS = ((re.compile(r"\bmonth(?:ly| by month)\b", re.I), 1.0), (re.compile(r"\bquarter(?:ly| by quarter)\b", re.I), 3.0),
                 (re.compile(r"\b(?:annual|yearly|year by year)\b", re.I), 12.0))


def _steps_months(history: Any) -> float | None:
    """Months of the newest forecast pack counted from its steps and the grain its request names, for a pack that has no dates.

    Round 20261203-102356 (SPX): the stored forecast had 24 steps and no future_dates, so _horizon_months was None and
    market_sentence returned "" without a word: the check market_stated then could not be met by the code that writes that
    sentence. The request said "month by month", so 24 steps are 24 months. None when the request names no grain."""
    for h in reversed(_flatten(history)):
        if not isinstance(_ok_result(h, "forecast_report"), dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else {}
        fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
        point = fc.get("point") if isinstance(fc.get("point"), list) else None
        goal = str((h.get("args") or {}).get("goal") or "") if isinstance(h.get("args"), dict) else ""
        for pattern, months in _GRAIN_MONTHS:
            if point and pattern.search(goal):
                return len(point) * months
        return None
    return None


def _last_observed_value(history: Any) -> float | None:
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
            v = (fc.get("last_observed") or {}).get("value") if isinstance(fc.get("last_observed"), dict) else None
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None
    return None


def check_market_band(history: Any, goal: str = "") -> dict | None:
    """The delivered range is not far narrower than the options market prices at the same horizon.

    Motivation: round 20261128-063203, SPX delivered a 24-month 10-90 range of about -12.6% to +11.4% (its backtest coverage
    was 56% against 80%) while its own sources quoted a VIX of 26.6. Logic: when the mission read an options-implied range
    (market_benchmark vix or gvz), the delivered log width at the last step is compared with the implied width at the same
    number of months (implied volatility reverting to its long-run median, opendata/market_benchmark.py). Below MARKET_NARROW
    times it blocks: implied volatility usually runs a few points above realised, which the margin allows, but a range half
    as wide as the market's claims a certainty the market does not have. None without both."""
    import math
    from prophet_agent.opendata import market_benchmark as mb
    bench = None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "market_benchmark")
        if isinstance(r, dict) and r.get("kind") in ("vix", "gvz") and isinstance(r.get("implied_vol_pct"), (int, float)):
            bench = r
            break
    band, months = _delivered_band(history), _horizon_months(history)
    if bench is None or band is None or months is None or band[0] <= 0 or band[1] <= band[0]:
        return None
    vol = mb.term_vol(float(bench["implied_vol_pct"]), float(bench.get("long_run_median_pct") or bench["implied_vol_pct"]),
                      months)
    implied = 2 * mb.Z90 * vol / 100.0 * math.sqrt(months / 12.0)
    width = math.log(band[1] / band[0])
    ratio = width / implied
    facts = (f"the delivered 10 to 90 range at {months:.0f} months is {band[0]:.5g} to {band[1]:.5g} ({width:.3f} log points); "
             f"{bench['kind'].upper()} {bench['implied_vol_pct']} on {bench.get('as_of')} implies {implied:.3f} log points at that "
             f"horizon (average volatility {vol:.1f}%; ratio {ratio:.2f}; source {bench.get('source_url')})")
    if ratio < MARKET_NARROW:
        return _check("band_vs_market", False, facts + ". The range is far narrower than the options market prices: widen it "
                      "(interval calibration on rolling origins, a volatility-scaled band, or scenarios with their own "
                      "uncertainty), or give the evidence that this horizon is calmer than the market expects")
    return _check("band_vs_market", True, facts)


def check_market_stated(answer: str, history: Any) -> dict | None:
    """The answer states the market's own forecast when the mission read it, so the reader can compare it with the model's.

    Motivation: round 20261128-063203, AURATE's lanes read that the market prices cuts to about 4.34% by the end of 2027 and
    the answer left it out while its centre rose to 5.44%; SPX's sources quoted a VIX of 26.6 and futures pricing, and the
    answer named neither. Logic: with a market_benchmark result, the answer must state one of its figures: an implied
    cash rate (average or forward) for au_cash_rate, or the implied volatility for vix and gvz. None without one."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "market_benchmark")
        if not isinstance(r, dict):
            continue
        if r.get("kind") == "au_cash_rate":
            figures = [float(p["rate"]) for p in r.get("implied_forwards") or [] if isinstance(p, dict)] + \
                      [float(v) for v in (r.get("implied_average") or {}).values() if isinstance(v, (int, float))]
            what = "the cash rate the bank bill curve implies (implied_average or implied_forwards)"
        else:
            figures = [float(r["implied_vol_pct"])] if isinstance(r.get("implied_vol_pct"), (int, float)) else []
            what = f"the {str(r.get('kind')).upper()} implied volatility and the range it implies"
        if not figures:
            return None
        if any(_stated(answer, f) for f in figures):
            return _check("market_stated", True, "the answer states the market's own forecast beside the model's")
        return _check("market_stated", False,
                      f"the mission read the market's own forecast ({what}, {r.get('source_url')}, {r.get('as_of')}) and the "
                      "answer does not state it. Say what the market prices, compare it with the forecast, and say why the "
                      "forecast differs where it does")
    return None


def _delivered_points(history: Any) -> list[float] | None:
    """The centre line of the newest single-series pack, or None."""
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
            pts = fc.get("point")
            return [float(v) for v in pts] if isinstance(pts, list) and pts else None
    return None


def setting_hint(history: Any, bad: list[str]) -> str:
    """A sentence naming the settings the newest season simulation was fitted with, when a figure the answer states is not in the evidence.

    Round 20261204-210500 (EPL): the answer wrote "half-life 180 days" in its first draft, the stored setting was 365, and the repair
    ("remove each figure") left it in, so the mission ended partial on 180. The stored settings are the figures to state. "" without
    a simulation or without a figure to repair."""
    if not bad:
        return ""
    for h in reversed(_flatten(history)):
        if _ok_result(h, "simulate_season") is None:
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else {}
        res = h.get("result") if isinstance(h.get("result"), dict) else {}
        st = next((x.get("settings") for x in (full, res) if isinstance(x.get("settings"), dict)), None)
        if not st:
            return ""
        parts = [f"{k.replace('_', ' ')} {st[k]:g}" for k in ("half_life_days", "market_weight", "xg_weight", "prior_sd")
                 if isinstance(st.get(k), (int, float)) and not isinstance(st.get(k), bool)]
        return ("The season simulation was fitted with " + ", ".join(parts) + " (its stored settings): where the draft names a setting, "
                "write that value. ") if parts else ""
    return ""


def market_sentence(history: Any) -> str:
    """One paragraph, written from stored figures alone, on what the market prices and how the forecast compares.

    Motivation: round 20261129-150148 (GOLD): the mission read GVZ at 35.84 and its implied range, and after two rewrites
    the answer still left it out, so a forecast with a range consistent with the options market ended partial on
    market_stated. The market's figures and the delivered pack are stored data, so the sentence is written here, as the
    accuracy paragraph is. Logic: for an options benchmark (vix, gvz), the implied 10-90 range at the horizon nearest the
    forecast's, beside the delivered range at its last step, and whether the forecast is wider, narrower or about as wide
    (log widths within 15 per cent); for the cash-rate curve, the implied averages beside the target and the forecast's
    centre at the same months. "" when there is no benchmark or no pack."""
    import math
    bench = None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "market_benchmark")
        if isinstance(r, dict):
            bench = r
            break
    if bench is None:
        return ""
    src = f"{bench.get('source_url')}, {bench.get('as_of')}"
    if bench.get("kind") in ("vix", "gvz"):
        band, months = _delivered_band(history), _horizon_months(history) or _steps_months(history)
        rows = [r for r in bench.get("implied_range") or [] if isinstance(r, dict)
                and all(isinstance(r.get(k), (int, float)) for k in ("months", "q10", "q90"))]
        # The range is the benchmark's width around the level it was asked about. A sub-agent asked for it around the VIX's own
        # 15.5 (round 20261203-102356), so the sentence compared 12 to 20 with a forecast of 6,600 to 11,000; the width carries
        # over to the series' last observed level.
        last, at = _last_observed_value(history), bench.get("level")
        if rows and isinstance(at, (int, float)) and at > 0 and last and abs(last / at - 1) > 0.1:
            rows = [{**r, "q10": r["q10"] * last / at, "q90": r["q90"] * last / at} for r in rows]
        vol = bench.get("implied_vol_pct")
        if band is None or months is None or not rows or not isinstance(vol, (int, float)) or band[0] <= 0 or band[1] <= band[0]:
            return ""
        row = min(rows, key=lambda r: abs(r["months"] - months))
        if row["q10"] <= 0 or row["q90"] <= row["q10"]:
            return ""
        ratio = math.log(band[1] / band[0]) / math.log(row["q90"] / row["q10"])
        cmp = "wider than" if ratio > 1.15 else "narrower than" if ratio < 1 / 1.15 else "about as wide as"
        name = str(bench.get("kind")).upper()
        fmt = (lambda v: f"{v:,.0f}") if row["q90"] >= 100 else (lambda v: f"{v:,.2f}")
        return (f"**What the market prices:** {name}, the {bench.get('what') or 'options-implied volatility'}, was {vol} on "
                f"{bench.get('as_of')} ({bench.get('source_url')}). With volatility reverting to its long-run median, the "
                f"options market's 10-90% range {row['months']} months ahead is {fmt(row['q10'])} to {fmt(row['q90'])}; "
                f"the forecast's range at its last step is {fmt(band[0])} to {fmt(band[1])}, {cmp} the market's. A "
                "risk-neutral range carries no drift, so it checks the width of the forecast's range, not its centre.")
    if bench.get("kind") == "au_cash_rate":
        avg = bench.get("implied_average") if isinstance(bench.get("implied_average"), dict) else {}
        target = (bench.get("target") or {}).get("value") if isinstance(bench.get("target"), dict) else None
        pts = _delivered_points(history) or []
        parts = []
        for tenor, k in (("1m", 1), ("3m", 3), ("6m", 6)):
            if isinstance(avg.get(tenor), (int, float)):
                own = f" (forecast centre at month {k}: {pts[k - 1]:.2f}%)" if len(pts) >= k else ""
                parts.append(f"{avg[tenor]}% over {k} month{'s' if k > 1 else ''}{own}")
        if not parts:
            return ""
        return ("**What the market prices:** the bank bill curve implies an average cash rate of " + "; ".join(parts)
                + (f", against a target of {target}%" if isinstance(target, (int, float)) else "")
                + f" ({src}; bank bill rates less their usual spread to overnight indexed swaps, an estimate). Where the "
                "forecast's centre differs from these, the market's own path is the better guide for the first months.")
    return ""


def add_market_sentence(answer: str, history: Any) -> str:
    """The answer with market_sentence appended when it does not already state the market's figures."""
    check = check_market_stated(answer, history)
    if check is None or check["ok"]:
        return answer
    para = market_sentence(history)
    return (answer.rstrip() + "\n\n" + para) if para else answer


def check_table_cells(answer: str, history: Any) -> dict | None:
    """An answer table's cells match the tables the tools printed for the same entity and column (runtime/table_cells.py).

    Live EPL: round 20261128-063203 put Nottingham Forest on 18 points (the printed standings say 9); round 20261128-091739
    typed a standings table of 28, 27, 26, 25, 24... with Brighton first on 28 (printed: second on 22). Blocks with the
    printed values, so the rewrite can correct each cell. None when no table cell can be judged."""
    from prophet_agent.runtime import table_cells
    if not answer or "|" not in answer:
        return None
    wrong = table_cells.mismatches(answer, history if isinstance(history, list) else [])
    if not wrong:
        return None
    fixes = "; ".join(f"{w['entity']}: in no table the tools printed (leave the row out)" if w.get("absent") else
                      f"{w['entity']} {w['label']}: the answer says {w['stated']}, the tools printed "
                      f"{', '.join(f'{p:g}' for p in w['printed'])}" for w in wrong[:8])
    return _check("answer_table_matches_data", False,
                  f"{len(wrong)} table cell(s) disagree with the tables the tools printed: {fixes}. Build the table from the "
                  "printed or downloaded data (a sandbox cell that prints it), not from memory, and copy its values")


# (goal pattern, sentence target) for priced assets whose news quotes the level in plain numbers.
_QUOTED_ASSETS = (
    (re.compile(r"\bgold\b|\bxau\b", re.I), re.compile(r"\bgold\b|\bxau", re.I)),
    (re.compile(r"s\s*&\s*p\s*500|\bspx\b|\bsp500\b", re.I),
     re.compile(r"(?:s\s*&\s*p\s*500|\bspx\b)(?!\s+(?:utilities|energy|financials?|health|information|industrials?|"
                r"materials|real estate|consumer|communication|equal|growth|value|dividend|esg|vix|volatility|"
                r"sector|low vol|momentum|quality|pure|top \d))", re.I)),
)
# Round 20261204-090648 (GOLD): Indian news quotes MCX gold in rupees per 10 grams with lakh grouping ("Rs 1,26,631"); the regex read
# "26,631" from it, three such quotes outvoted the three dollar ones and the right series was held. A level is not read from the tail of
# a number grouped in twos, and a sentence in rupees (Rs, per 10 grams, MCX) is not a dollar quote.
# Round 20261129-232627 (SPX): one sentence quotes several indices ("the Nasdaq Composite leaped 6.51% to close at
# 24,089.56, while the S&P 500 jumped 4.73% to 7,237.17"), and the first level in it was read as the S&P 500's. A quote is
# now read only from the clause after the asset's name, up to the next index or asset named.
_OTHER_ASSET = re.compile(r"\b(?:nasdaq|dow\b|djia|russell|ftse|nikkei|dax|stoxx|cac|hang seng|asx|kospi|nifty|sensex|"
                          r"topix|tsx|bitcoin|ether|treasur\w*|yields?\b|oil|crude|brent|wti|silver|copper|platinum|"
                          r"palladium|dollar index|dxy|vix|euro\b|yen\b)", re.I)
_QUOTE = re.compile(r"\b(?:trad\w*|settled|closed|ended|rose|fell|slipp\w*|dipp\w*|dropp\w*|gain\w*|los[ets]\w*|up|down|"
                    r"was|is|at|near|around|to)\b[^.$\n]{0,25}?\$?\s?(?<![\d,])(?P<v>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{4,5}(?:\.\d+)?)"
                    r"(?!\d|,\d|\s*(?:%|per ?cent|bp|basis|tonnes|t\b|million|billion|baht))", re.I)
_NOT_A_QUOTE = re.compile(r"\brecord\b|\bpeak\b|\btarget|\bforecast|\bsupport\b|\bresistance\b|\bline in\b|\btoward|"
                          r"\bbelow\b|\babove\b|\bhigh of\b|\blow of\b|\baverage|\brealized\b|\breach\w*|\bby (?:end|december|"
                          r"january|the end)|\bfrom \$|[₹€£¥]|\bper gram\b|\brupees?\b|\byuan\b|\bbaht\b|\bA\$|\bC\$|\bAUD\b|\bINR\b|"
                          r"\bRs\.?(?=\s?\d)|\bper 10 ?g(?:rams?)?\b|\bMCX\b", re.I)
QUOTE_RATIO = 1.5      # the series' last value and the median quote may differ by this factor before the check holds


def _asset_quote(sentence: str, asset: re.Pattern) -> float | None:
    """The level a sentence quotes for the asset: the first quote in the clause after the asset's name, before another
    index or asset is named. A plain four-digit number from 1900 to 2100 with no comma, decimals or currency sign is a year
    ("for the quarter ended September 30, 2026"), not a level."""
    for name in asset.finditer(sentence):
        clause = sentence[name.start():name.end() + 140]
        other = _OTHER_ASSET.search(clause, name.end() - name.start())
        if other:
            clause = clause[:other.start()]
        for m in _QUOTE.finditer(clause):
            raw = m.group("v")
            value = float(raw.replace(",", ""))
            if ("," not in raw and "." not in raw and 1900 <= value <= 2100
                    and not clause[:m.start("v")].rstrip().endswith("$")):
                continue
            return value
    return None


def check_price_anchor(history: Any, goal: str = "") -> dict | None:
    """A price series ends near where the market quotes the asset, in sources the mission read.

    Round 20261128-125459 (GOLD): the series forecast as gold ended at 6,775 (a fertiliser column in $/mt), while 30 and
    more fetched passages dated November quoted spot gold between $3,445 and $3,875; every figure came from a tool, so no
    grounding check saw it. Logic: for gold and the S&P 500, sentences in research sources dated on or after the series'
    last observation that name the asset and quote it (a trading verb, then a level; targets, records, averages,
    support lines and expectations are skipped) give the market's level. With three quotes or more, a series whose last
    value is more than QUOTE_RATIO times away from their median is held: check that it is the asset and the unit asked for,
    and bring it up to date."""
    asset = next((target for pattern, target in _QUOTED_ASSETS if pattern.search(goal or "")), None)
    if asset is None:
        return None
    fc = None
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            fc = full.get("forecast") if isinstance(full, dict) else None
            break
    if not isinstance(fc, dict) or not isinstance(fc.get("last_observed"), dict):
        return None
    try:
        end, last_v = str(fc["last_observed"]["date"])[:10], float(fc["last_observed"]["value"])
    except (KeyError, TypeError, ValueError):
        return None
    if last_v <= 0:
        return None
    quotes: list[tuple[float, str, str]] = []
    for h in _flatten(history):
        if h.get("kind") != "tool" or h.get("tool") not in contracts.RESEARCH_TOOLS or h.get("error"):
            continue
        rows: list[tuple[str, str, str]] = []
        _dated_texts(h.get("full") if isinstance(h.get("full"), dict) else h.get("result"), rows)
        for date, url, text in rows:
            if date < end:
                continue
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
                if _LEVEL_FUTURE.search(sentence) or _NOT_A_QUOTE.search(sentence):
                    continue
                v = _asset_quote(sentence, asset)
                if v is not None:
                    quotes.append((v, date, sentence.strip()[:160]))
    uniq = list({(q[0], q[1]): q for q in quotes}.values())
    if len(uniq) < 3:
        return None
    vals = sorted(q[0] for q in uniq)
    median = vals[len(vals) // 2]
    if 1 / QUOTE_RATIO <= last_v / median <= QUOTE_RATIO:
        return _check("price_level_matches_quotes", True,
                      f"the series ends at {last_v:g} and {len(uniq)} quotes dated after it have a median of {median:g}")
    newest = max(uniq, key=lambda q: q[1])
    return _check("price_level_matches_quotes", False,
                  f"the series ends at {last_v:g} on {end}, but {len(uniq)} quotes in sources dated after it have a median of "
                  f"{median:g} (newest {newest[1]}: \"{newest[2]}\"). Check that the series is the asset and the unit asked "
                  "for (the column's name and unit in the file, not its position), bring it up to date, and forecast again")


_CITED_STEP = re.compile(r"\b([a-z][a-z_]*)?\s*(?:step|observation|#)\s*(\d+)\b", re.I)


_CITED_TOOL = re.compile(r"\b(\d{1,4})\s*:\s*([a-z][a-z_]{3,})\b", re.I)


def _cited_calls(evidence: str, history: Any) -> list[dict]:
    """The tool calls an evidence string cites by step ("web_research step 20", "step 9"): step N is history[N-1], the
    numbering read_observation pages by. A cited sub-agent report yields its calls of the named tool. Only successful calls
    that are not the model's own record count; a step that is not the named tool cites nothing.

    Round 20261129-203444 (SPX): scenarios cited "market_benchmark step 9" and "web_research step 20"; the trace matched text
    only, so a citation of a real call never traced and the answer ended partial."""
    if not isinstance(history, list):
        return []
    out: list[dict] = []
    for m in _CITED_STEP.finditer(evidence or ""):
        name, n = (m.group(1) or "").lower(), int(m.group(2))
        if name in ("step", "observation"):
            name = ""
        stamped = [x for x in history if isinstance(x, dict) and x.get("step") == n]
        if stamped:
            h = stamped[-1]          # the number the observation carried when the planner read it
        elif 1 <= n <= len(history) and isinstance(history[n - 1], dict):
            h = history[n - 1]
        else:
            continue
        calls = [h] if h.get("kind") == "tool" else (
            [e for e in h.get("evidence") or [] if isinstance(e, dict) and e.get("kind") == "tool"]
            if h.get("kind") == "subagent" else [])
        for c in calls:
            if not _ok_call(c) or c.get("tool") in _SELF:
                continue
            # Round 20261211-162152 (GOLD e24cd65e): "Kalshi fed funds rate markets step 10" read "markets" as the tool, so the
            # prediction_markets call at step 10 was never matched and a correct complement (0.28 = 1 - 0.72) was refused. A
            # word that is a whole part of the tool's name names it.
            tool = str(c.get("tool") or "")
            if not name or tool == name or name in tool.split("_"):
                out.append(c)
    # Round 20261201-190738 (AUUNEMP): a scenario cited "12:recession_probability (NFCI model 10.9%)", the planner's own "N:tool"
    # form, with N two off the call's step. The tool named is what the evidence points at, and the number is a pointer to it:
    # the newest successful call of that tool cites it when the numbered step is not that tool.
    if not out:
        for m in _CITED_TOOL.finditer(evidence or ""):
            tool = m.group(2).lower()
            calls = [x for x in history if isinstance(x, dict) and x.get("kind") == "tool" and x.get("tool") == tool
                     and _ok_call(x) and tool not in _SELF]
            if calls:
                out.append(calls[-1])
    # Round 20261201-135440 (AURATE): a scenario cited "sub-agent a10 (EIA STEO: Brent $86 2027) + sub-agent a11"; a sub-agent
    # named by its id cites its own successful calls, as a step number that lands on its report does.
    named = set(_AGENT_CITE.findall(evidence or ""))
    if named:
        for h in history:
            if isinstance(h, dict) and h.get("kind") == "subagent" and h.get("agent_id") in named:
                out += [c for c in h.get("evidence") or [] if isinstance(c, dict) and c.get("kind") == "tool"
                        and not c.get("seeded") and _ok_call(c) and c.get("tool") not in _SELF]
    return out


_AGENT_CITE = re.compile(r"\b(?:sub-?agents?|researcher|analyst|modeler|verifier|lane|agent)\s+(a\d{1,3})\b", re.I)
_RESEARCH_TOOLS = ("web_research", "web_fetch", "web_search", "find_in_page")
_SOURCE_ID = re.compile(r"\bS(\d{1,3})\b")
_URLISH = re.compile(r"(?:https?://)?(?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/[^\s,;)\]]*)?", re.I)
_FIGURE = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w])")
_GENERIC_SOURCE_WORDS = {"bank", "research", "global", "commodity", "commodities", "group", "capital", "markets",
                         "the", "official", "reserve", "consensus", "analysts", "survey", "forecast", "outlook"}


def _numbers_in(text: str) -> set[float]:
    """The numbers written in text, thousands separators read ("4,650" is 4650)."""
    out: set[float] = set()
    for m in _FIGURE.finditer(text or ""):
        try:
            out.add(round(float(m.group(1).replace(",", "")), 6))
        except ValueError:
            continue
    return out


def _value_numbers(value: Any) -> list[tuple[float, int]]:
    """The figures a benchmark value states, each with its written decimals: "$3,200/oz by end-2027" is [(3200, 0)]; years
    are dropped when a figure remains."""
    nums = []
    for m in _FIGURE.finditer(str(value or "")):
        raw = m.group(1).replace(",", "")
        nums.append((round(float(raw), 6), len(raw.split(".")[1]) if "." in raw else 0))
    figures = [n for n in nums if not (n[0].is_integer() and 1990 <= n[0] <= 2100)] or nums
    # "1-month 10-90 range", "12m", "top 4": small whole numbers are labels that any table holds; a figure with decimals
    # or above 100 is what identifies the forecast. The labels count only when nothing else is stated.
    telling = [n for n in figures if n[1] > 0 or n[0] > 100]
    return list(dict.fromkeys(telling or figures))


_NOT_A_VALUE = re.compile(r"\bnot (?:retrieved|available|found|obtained|fetched|published)\b|\bunavailable\b|"
                          r"\bblocked\b|\bHTTP \d{3}\b|\bn/?a\b", re.I)
_LANE_REF = re.compile(r"\b(a\d{1,2})\b")


def _found(want: list[tuple[float, int]], text: str) -> bool:
    """Two thirds of the value's figures (at least one) are written in text, a figure matching any number that rounds to
    it at its written precision (3,621 matches 3621.45; 23.8 matches 23.84), or the same share written as a percentage."""
    have = sorted(_numbers_in(text))
    def hit(v: float, d: int) -> bool:
        half = 0.5 * 10 ** -d + 1e-9
        forms = [(v, half)] + ([(v / 100.0, half / 100.0)] if v <= 100 else [])
        for target, tol in forms:
            i = bisect.bisect_left(have, target - tol)
            if i < len(have) and have[i] <= target + tol:
                return True
        return False
    hits = sum(1 for v, d in want if hit(v, d))
    return hits >= max(1, -(-2 * len(want) // 3))


def _source_records(call: dict) -> list[dict]:
    """The pages a research call read, each with its id, address, date and readable text (title, passages, text)."""
    body = call.get("full") if isinstance(call.get("full"), dict) else call.get("result")
    if call.get("tool") not in _RESEARCH_TOOLS:
        # A cited data or market call (market_benchmark, download_open_data, a sandbox cell): its stored result is the page.
        return [{"id": None, "url": f"{call.get('tool')} step {call.get('step', '?')}", "urls": [], "date": None,
                 "text": json.dumps(body, default=str)}]
    if not isinstance(body, dict):
        return []
    def text_of(d: dict) -> str:
        parts = [str(d.get(k) or "") for k in ("title", "snippet", "preview", "text")]
        parts += [str(p.get("text") or "") for p in d.get("passages") or [] if isinstance(p, dict)]
        if d.get("tables"):
            parts.append(json.dumps(d.get("tables"), default=str))
        return "\n".join(x for x in parts if x)
    rows = body.get("sources") if isinstance(body.get("sources"), list) else (
        body.get("hits") if isinstance(body.get("hits"), list) else [body])
    out = []
    for d in rows:
        if not isinstance(d, dict):
            continue
        url = str(d.get("final_url") or d.get("url") or (call.get("args") or {}).get("url") or "")
        out.append({"id": d.get("id"), "url": url, "urls": [_norm(u) for u in (d.get("url"), d.get("final_url"), url) if u],
                    "date": str(d.get("date") or "")[:10] or None, "text": text_of(d)})
    return out


def data_end(history: Any) -> str | None:
    """The last observed date of the newest forecast, else the newest data_end a research call was given (YYYY-MM-DD)."""
    flat = _flatten(history)
    for h in reversed(flat):
        for tool in ("forecast_report", "timesfm_forecast", "forecast"):
            r = _ok_result(h, tool)
            if not isinstance(r, dict):
                continue
            full = h.get("full") if isinstance(h.get("full"), dict) else r
            fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else full
            last = fc.get("last_observed") if isinstance(fc, dict) else None
            if isinstance(last, dict) and re.match(r"\d{4}-\d{2}-\d{2}", str(last.get("date") or "")):
                return str(last["date"])[:10]
    ends = [str((h.get("args") or {}).get("data_end"))[:10] for h in flat
            if h.get("tool") == "web_research" and isinstance(h.get("args"), dict)
            and re.match(r"\d{4}-\d{2}-\d{2}", str((h.get("args") or {}).get("data_end") or ""))]
    return max(ends) if ends else None


def trace_benchmark(bench: dict, history: Any, end: str | None = None) -> dict:
    """Where a recorded benchmark's value was read, and whether that page is newer than the data.

    Round 20261129-203444 (GOLD): the driver map recorded "Goldman Sachs Commodity Research: $3,200/oz by end-2027" and
    "JPMorgan: $3,400/oz by mid-2027", citing "web_research step 9, source S6" and S7. Step 9 was the backtest; in the
    research call (step 8) S6 was a daily market report with no gold forecast and S7 said Goldman sees $4,213 in early
    2027. The finish check traced the evidence by text, so the word "web_research" alone counted it.
    Logic: the value's figures must be written in the page the evidence cites (its step and source id, or its address).
    A citation that misses is read against every page this mission fetched that also names the benchmark's source; a figure
    found nowhere is not a benchmark. A page dated before the data's last point is older than the data, so its forecast
    was made on less than the series shows. Returns {status, url, date}: status traced, traced_elsewhere, value_not_found,
    older_than_data, or no_value (a value with no figure to look for)."""
    if _NOT_A_VALUE.search(str(bench.get("value") or "")):
        return {"status": "not_a_value"}
    nums = _value_numbers(bench.get("value"))
    if not nums:
        return {"status": "no_value"}
    flat = _flatten(history)
    calls = [h for h in flat if h.get("kind") == "tool" and h.get("tool") in _RESEARCH_TOOLS and _ok_call(h)]
    evidence = str(bench.get("evidence") or "")
    ids = {f"S{m}" for m in _SOURCE_ID.findall(evidence)}
    cited = list(_cited_calls(evidence, history))
    lanes = set(_LANE_REF.findall(evidence))
    if lanes and isinstance(history, list):
        # "a4: S2": source S2 of research lane a4.
        cited += [e for h in history if isinstance(h, dict) and h.get("kind") == "subagent" and h.get("agent_id") in lanes
                  for e in h.get("evidence") or [] if isinstance(e, dict) and e.get("kind") == "tool" and _ok_call(e)
                  and e.get("tool") not in _SELF]
    addresses = [_norm(m.group(0)) for m in _URLISH.finditer(evidence)]
    cand: list[dict] = []
    for c in cited:
        cand += [r for r in _source_records(c) if not ids or r["id"] in ids or r["id"] is None]
    if addresses:
        for c in calls:
            cand += [r for r in _source_records(c) if any(a in u for a in addresses for u in r["urls"])]
    if not cand and ids:
        for c in calls:
            cand += [r for r in _source_records(c) if r["id"] in ids]
    if True:
        # "market_benchmark (run 2)", "run d18e71ea...": the named tool's calls, or the call that holds the run id, after
        # the cited ones (a step number off by one still finds the call the evidence names).
        allcalls = [h for h in flat if h.get("kind") == "tool" and _ok_call(h) and h.get("tool") not in _SELF]
        where = evidence + " " + str(bench.get("source") or "")
        named = {str(h.get("tool")) for h in allcalls if re.search(rf"\b{re.escape(str(h.get('tool')))}\b", where)}
        runs = re.findall(r"\b[0-9a-f]{32}\b", where)
        for h in allcalls:
            held = json.dumps([h.get("args"), h.get("result"), h.get("full")], default=str) if runs else ""
            if h.get("tool") in named or (runs and any(r in held for r in runs)):
                cand += _source_records(h)
    match = next((r for r in cand if _found(nums, r["text"])), None)
    status = "traced" if match is None or not ids or match["id"] is None or match["id"] in ids else "traced_elsewhere"
    if match is None:
        words = [w for w in re.findall(r"[a-z]{4,}", str(bench.get("source") or "").lower()) if w not in _GENERIC_SOURCE_WORDS]
        if words:
            for c in calls:
                match = next((r for r in _source_records(c) if words[0] in r["text"].lower() and _found(nums, r["text"])),
                             None)
                if match:
                    status = "traced_elsewhere"
                    break
    if match is None:
        return {"status": "value_not_found"}
    if end and match["date"] and match["date"] < end:
        return {"status": "older_than_data", "url": match["url"], "date": match["date"], "data_end": end}
    return {"status": status, "url": match["url"], "date": match["date"]}


def ground_benchmarks(args: Any, history: Any) -> tuple[Any, list[str]]:
    """A driver_map record keeps only the benchmarks whose value is written in a page this mission read, newer than the
    data. Decided from the stored history, so a replay builds the same arguments. Returns the arguments and one note per
    benchmark left out. A benchmark found on another page than the one cited keeps that page as its evidence."""
    if not isinstance(args, dict) or args.get("action") != "record" or not isinstance(args.get("benchmarks"), list):
        return args, []
    from prophet_agent.tools.fundamentals_tool import normalise_benchmark
    end = data_end(history)
    kept, notes = [], []
    for b in map(normalise_benchmark, args["benchmarks"]):
        if not isinstance(b, dict):
            kept.append(b)
            continue
        t = trace_benchmark(b, history, end)
        label = f"{str(b.get('source') or 'unnamed')[:60]} ({str(b.get('value'))[:40]})"
        if t["status"] == "value_not_found":
            notes.append(f"{label}: the value is not written in the page it cites ({str(b.get('evidence'))[:80]}) or in any "
                         "page this mission read that names that source; left out. Record only figures read from a page")
        elif t["status"] == "older_than_data":
            notes.append(f"{label}: its page ({t['url'][:80]}) is dated {t['date']}, before the data's last point "
                         f"{t['data_end']}, so the forecast predates what the series shows; left out. Search for a newer one")
        elif t["status"] == "traced_elsewhere":
            kept.append({**b, "evidence": f"{str(b.get('evidence') or '')[:180]}; read from {t['url']}"[:300]})
        else:
            kept.append(b)
    if not notes and kept == args["benchmarks"]:
        return args, []
    return {**args, "benchmarks": kept}, notes


_MARKET_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MARKET_STOP_WORDS = frozenset({
    "a", "an", "and", "any", "at", "after", "before", "by", "for", "from", "in", "into", "is", "it",
    "of", "on", "or", "the", "this", "through", "to", "will", "with", "year", "meeting", "rates", "rate",
    "fund", "funds", "bps", "bp", "percent", "per", "cent", "end", "mid", "longer", "faster", "slower",
})
_MARKET_OUTCOMES = (
    ("cut", re.compile(r"\b(?:cut|cuts|cutting|lower|lowers|lowering|decrease|decreases|decreasing|reduce|reduces|reducing|fall|falls|falling|below|under)\b|↓", re.I)),
    ("raise", re.compile(r"\b(?:hike|hikes|hiking|raise|raises|raising|increase|increases|increasing|tighten|tightens|tightening|above|higher|rise|rises|rising)\b|↑", re.I)),
    ("hold", re.compile(r"\b(?:hold|holds|holding|held|maintain|maintains|maintaining|pause|pauses|paused|unchanged)\b|\bno\s+change\b", re.I)),
    ("recession", re.compile(r"\brecession\b", re.I)),
    ("title", re.compile(r"\b(?:title|champion|championship|winner|wins?|winning)\b", re.I)),
    ("top_four", re.compile(r"\btop[ -]?(?:four|4)\b|\bchampions league qualification\b", re.I)),
    ("relegation", re.compile(r"\brelegat(?:e|ed|es|ing|ion)\b", re.I)),
)
_MARKET_TOKEN_ALIASES = {
    "cuts": "cut", "cutting": "cut", "lower": "cut", "lowers": "cut", "lowering": "cut",
    "decrease": "cut", "decreases": "cut", "decreasing": "cut", "reduce": "cut", "reduces": "cut",
    "reducing": "cut", "fall": "cut", "falls": "cut", "falling": "cut",
    "hike": "raise", "hikes": "raise", "hiking": "raise", "raise": "raise", "raises": "raise",
    "raising": "raise", "increase": "raise", "increases": "raise", "increasing": "raise", "tighten": "raise",
    "tightens": "raise", "tightening": "raise", "above": "raise", "higher": "raise", "rise": "raise",
    "rises": "raise", "rising": "raise", "hold": "hold", "holds": "hold", "holding": "hold", "held": "hold",
    "maintain": "hold", "maintains": "hold", "maintaining": "hold", "pause": "hold", "pauses": "hold",
    "paused": "hold", "unchanged": "hold", "champion": "title", "championship": "title", "winner": "title",
    "wins": "title", "winning": "title", "relegation": "relegation", "relegated": "relegation",
    "below": "cut", "under": "cut",
}


def _market_scope(text: str) -> tuple | None:
    """The explicit horizon in a scenario or contract: meeting, year, midyear, or relative year."""
    low = text.lower().replace("–", "-").replace("—", "-")
    # "Jan 2027", "27 Jan 2027" and "Jan 27, 2027": a day may sit between the month and the year (Kalshi writes its meeting
    # questions that way, and round 20261210-081520 refused a matching contract because its scope read as the bare year).
    month_pattern = (r"\b(" + "|".join(sorted(_MARKET_MONTHS, key=len, reverse=True))
                     + r")\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(20\d{2})\b")
    month = re.search(month_pattern, low)
    if month:
        return ("month", _MARKET_MONTHS[month.group(1).rstrip(".")], int(month.group(2)))
    mid = re.search(r"\bmid(?:[- ]year)?[- ]?(20\d{2})\b|\bmid[- ]year\s+(20\d{2})\b", low)
    if mid:
        return ("midyear", int(mid.group(1) or mid.group(2)))
    year = re.search(r"\b(20\d{2})\b", low)
    if year:
        return ("year", int(year.group(1)))
    for phrase in ("this year", "next year"):
        if re.search(r"\b" + phrase + r"\b", low):
            return ("relative", phrase)
    return None


def _market_month_tokens(text: str) -> set[int]:
    """Month names constrain a contract even when the displayed text omits its year."""
    low = text.lower().replace("–", "-").replace("—", "-")
    pattern = r"\b(" + "|".join(sorted(_MARKET_MONTHS, key=len, reverse=True)) + r")\.?\b"
    return {_MARKET_MONTHS[match.group(1).rstrip(".")] for match in re.finditer(pattern, low)}


def _market_end_month_scope(event: dict, market: dict) -> tuple | None:
    """Use a contract's settlement date to resolve a month-only meeting title."""
    raw = str(market.get("ends") or event.get("ends") or "")[:10]
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", raw):
        return None
    year, month, _ = map(int, raw.split("-"))
    if not 1 <= month <= 12:
        return None
    return ("month", month, year)


def _market_meeting_qualifier(text: str) -> str | None:
    """Distinguish a named meeting from an existential all-year rate outcome."""
    low = text.lower().replace("–", "-").replace("—", "-")
    if re.search(r"\b(?:any|each|every|all)\s+(?:future\s+)?meetings?\b", low):
        return "any"
    for phrase, value in (("first", "first"), ("1st", "first"), ("initial", "first"),
                          ("second", "second"), ("2nd", "second"), ("third", "third"), ("3rd", "third"),
                          ("last", "last"), ("final", "last"), ("next", "next"), ("upcoming", "next")):
        if re.search(rf"\b{phrase}\s+meeting\b", low):
            return value
    return None


def _market_event_words(text: str) -> set[str]:
    """Comparable event anchors after normalising common central-bank and market wording."""
    low = text.lower()
    low = re.sub(r"\bfederal reserve(?: system)?\b|\bfed funds\b|\bfederal funds\b|\bfomc\b", " fed ", low)
    low = re.sub(r"\breserve bank of australia\b|\brba\b", " rba ", low)
    low = re.sub(r"\bunited states\b|\bu\.s\.\b|\bamerica\b|\bamerican\b", " us ", low)
    low = re.sub(r"\bno\s+change\b|\bunchanged\b", " hold ", low)
    low = re.sub(r"\btop[ -]?(?:four|4)\b", " topfour ", low)
    words = re.findall(r"[a-z]+|20\d{2}", low)
    canonical = {_MARKET_TOKEN_ALIASES.get(w, w) for w in words}
    return {w for w in canonical if w not in _MARKET_STOP_WORDS and not w.isdigit()}


_MARKET_AMOUNT = re.compile(
    r"(?<![\w.])(?P<symbol>[$£€])?\s*(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%|bps?|basis\s+points?)?",
    re.I,
)


def _market_amounts(text: str) -> set[tuple[float, str]]:
    """Thresholds and units that define the contract outcome, excluding calendar years and dates."""
    amounts: set[tuple[float, str]] = set()
    for match in _MARKET_AMOUNT.finditer(text):
        symbol, unit = match.group("symbol"), (match.group("unit") or "").lower().replace(" ", "")
        if not symbol and not unit:
            prefix = text[max(0, match.start() - 24):match.start()]
            if not re.search(r"\b(?:above|below|over|under|at|reach|reaches|hit|hits)\s*$", prefix, re.I):
                continue
            unit = "value"
        elif unit in ("bp", "bps", "basispoint", "basispoints"):
            unit = "bp"
        elif unit == "%":
            unit = "%"
        else:
            unit = "value"
        try:
            value = float(match.group("value").replace(",", ""))
        except ValueError:
            continue
        amounts.add((round(value, 8), unit))
    return amounts


def _market_contract_matches_scenario(event: dict, market: dict, scenario: dict) -> bool:
    """A price only supports the named outcome when its event and explicit time scope agree."""
    name = str(scenario.get("name") or "").strip()
    if not name:
        return False
    fields = [str(x or "") for x in (event.get("title"), market.get("question"), market.get("label")) if str(x or "").strip()]
    contract = " ".join(fields)
    if len(_market_event_words(name) & _market_event_words(contract)) < 2:
        return False
    # The market row expresses its YES outcome; the parent title may describe the broader event and
    # contain other outcomes. Use it only when the row itself has no outcome wording.
    row_fields = [str(x or "") for x in (market.get("question"), market.get("label")) if str(x or "").strip()]
    row_outcomes = [_market_outcome_flags(field) for field in row_fields]
    explicit_row_outcomes = [outcome for outcome in row_outcomes if outcome]
    if len({frozenset(outcome) for outcome in explicit_row_outcomes}) > 1:
        return False
    contract_outcomes = explicit_row_outcomes[0] if explicit_row_outcomes else _market_outcome_flags(str(event.get("title") or ""))
    if _market_outcome_flags(name) != contract_outcomes:
        return False
    # Event titles often carry the date while row labels carry the outcome. They must agree when
    # both state a horizon; joining them first would let a conflicting parent title mask the row.
    scopes = {_market_scope(field) for field in fields if _market_scope(field) is not None}
    if len(scopes) > 1:
        return False
    contract_scope = next(iter(scopes)) if scopes else None
    month_tokens = set().union(*(_market_month_tokens(field) for field in fields))
    if len(month_tokens) > 1:
        return False
    if month_tokens:
        month = next(iter(month_tokens))
        end_scope = _market_end_month_scope(event, market)
        if end_scope:
            if end_scope[1] != month:
                return False
            if contract_scope and contract_scope[0] == "month" and contract_scope != end_scope:
                return False
            if contract_scope and contract_scope[0] == "year" and contract_scope[1] != end_scope[2]:
                return False
            contract_scope = end_scope
        elif not contract_scope or contract_scope[0] != "month":
            # A bare month (or month plus an unlinked year) cannot establish which contract year is meant.
            return False
    if _market_scope(name) != contract_scope:
        return False
    scenario_qualifier = _market_meeting_qualifier(name)
    qualifiers = {_market_meeting_qualifier(field) for field in fields if _market_meeting_qualifier(field) is not None}
    if len(qualifiers) > 1:
        return False
    contract_qualifier = next(iter(qualifiers)) if qualifiers else None
    if scenario_qualifier not in (None, "any") and contract_qualifier != scenario_qualifier:
        return False
    if contract_qualifier not in (None, "any") and scenario_qualifier != contract_qualifier:
        return False
    if _market_amounts(name) != _market_amounts(contract):
        return False
    return True


_MARKET_ROW_PRICE = re.compile(
    r"^\s*(?P<label>.+?)\s*:\s*(?P<price>\d+(?:\.\d+)?)\s*%\s*(?P<flags>\([^)]*\))?\s*$"
)


def _prediction_market_rows(event: dict) -> list[dict]:
    """Normalize event rows from both the object form and the live tool's ``label: YES%`` form."""
    rows = []
    for raw in event.get("markets") or []:
        if isinstance(raw, dict):
            rows.append(raw)
            continue
        if not isinstance(raw, str):
            continue
        match = _MARKET_ROW_PRICE.fullmatch(raw)
        if not match:
            continue
        percent = float(match.group("price"))
        if not 0 <= percent <= 100:
            continue
        flags = match.group("flags") or ""
        rows.append({"label": match.group("label").strip(), "yes": percent / 100,
                     "thin": bool(re.search(r"\bthin\b", flags, re.I)), "ends": event.get("ends")})
    return rows


def _market_outcome_flags(text: str) -> set[tuple[str, bool]]:
    """Outcome categories with polarity; a negated contract cannot support its positive opposite."""
    low = text.lower().replace("’", "'")
    low = re.sub(r"\b(?:won't|wouldn't|doesn't|didn't|don't|isn't|aren't|wasn't|weren't|can't|cannot)\b", "not", low)
    flags: set[tuple[str, bool]] = set()
    for key, pattern in _MARKET_OUTCOMES:
        for match in pattern.finditer(low):
            prefix = low[max(0, match.start() - 48):match.start()]
            negated = bool(re.search(r"\b(?:not|never|no|without)\b(?:\W+\w+){0,2}\W*$", prefix))
            if re.search(r"\bnot\s+only\b\W*$", prefix):
                negated = False
            flags.add((key, negated))
    return flags


def _probability_in(p: Any, text: str) -> bool:
    """True when p is written as a share or a percentage in one result sentence."""
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return False
    share = float(p)
    pct = 100 * share
    pats = [rf"(?<![\d.]){re.escape(f'{share:.2f}')}(?!\d)",
            rf"(?<![\d.]){re.escape(f'{share:g}')}(?!\d)",
            rf"(?<![\d.]){re.escape(f'{pct:g}')}(?:\.0+)?\s*(?:%|per ?cent|percent)"]
    if any(re.search(pt, text) for pt in pats):
        return True
    # A market's YES share can be rounded to the nearest tenth of a percentage point in prose.
    near = [float(x) for x in re.findall(r"(?<![\d.])0\.\d{1,4}(?!\d)", text)]
    near += [float(x) / 100 for x in re.findall(r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s*%", text)]
    return any(abs(v - share) <= 0.002 for v in near)


_ABOVE_ROW = re.compile(r"^\s*(?:above|over|more than|greater than|at least)\s+\$?(\d[\d,]*(?:\.\d+)?)\s*(?:%|bp)?\s*$", re.I)
_BELOW_NAME = re.compile(r"\b(?:at or below|at or under|no (?:higher|more) than|below|under|at most|up to)\s+\$?(\d[\d,]*(?:\.\d+)?)", re.I)


def _threshold_complement(market: dict, scenario: dict, probability: float) -> bool:
    """True when the scenario is the 'at or below X' side of an 'Above X' contract and its probability is one minus the YES price.

    Round 20261210-081520 (GOLD 5f8ce717): "Fed funds rate at or below 4.25% after the 27 Jan 2027 meeting" at 0.315, from Kalshi's
    'Above 4.25%: 68.5%' for that meeting. 1 - 0.685 is 0.315, so the price is stored and the scenario is its complement; the strict
    label check refused it because it compared the probability to the YES price only. Only a threshold row with the same number
    qualifies, so a different event or level is still refused."""
    row = _ABOVE_ROW.match(str(market.get("label") or market.get("outcome") or market.get("name") or ""))
    below = _BELOW_NAME.search(str(scenario.get("name") or ""))
    yes = market.get("yes")
    if not row or not below or not isinstance(yes, (int, float)) or isinstance(yes, bool):
        return False
    same = float(row.group(1).replace(",", "")) == float(below.group(1).replace(",", ""))
    return same and abs((1.0 - float(yes)) - probability) <= 0.002


def _above_twin(scenario: dict) -> dict:
    """The scenario with its 'at or below X' wording written as 'above X', the side the contract prices, so the event, time scope
    and polarity checks compare like with like."""
    return {**scenario, "name": _BELOW_NAME.sub(lambda m: f"above {m.group(1)}", str(scenario.get("name") or ""))}


def _result_has_market_probability(call: dict, scenario: dict) -> bool:
    """Only a matching structured event contract can establish a scenario's market probability.

    Generic research pages can contain the same number as a probability for another event, or as an unrelated rate, change,
    or source hash. Those values do not price a scenario; use the prediction_markets result's liquid YES quote instead.
    """
    body = call.get("full") if isinstance(call.get("full"), dict) else call.get("result")
    probability = scenario.get("probability") if isinstance(scenario, dict) else None
    if not isinstance(body, dict) or not isinstance(probability, (int, float)) or isinstance(probability, bool):
        return False
    if call.get("tool") == "prediction_markets":
        cited_urls = [_norm(url.rstrip(".,;!?)")) for url in
                      re.findall(r"https?://[^\s,;|)]+", str(scenario.get("evidence") or ""), re.I)]
        for event in body.get("events") or []:
            if not isinstance(event, dict):
                continue
            if cited_urls and _norm(str(event.get("url") or "")) not in cited_urls:
                continue
            if event.get("exclusive") and event.get("coherent") is not True:
                continue
            for market in _prediction_market_rows(event):
                if (isinstance(market, dict) and isinstance(market.get("yes"), (int, float))
                        and not isinstance(market.get("yes"), bool) and market.get("thin") is False
                        and ((abs(float(market["yes"]) - float(probability)) <= 0.002
                              and _market_contract_matches_scenario(event, market, scenario))
                             or (_threshold_complement(market, scenario, float(probability))
                                 and _market_contract_matches_scenario(event, market, _above_twin(scenario))))):
                    return True
        return False
    if call.get("tool") != "web_fetch":
        return False

    def strings(value: Any):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for key, item in value.items():
                if str(key).lower() not in {"url", "source_url", "sha256", "hash", "id", "source_id"}:
                    yield from strings(item)
        elif isinstance(value, list):
            for item in value:
                yield from strings(item)

    scenario_name = str(scenario.get("name") or "")
    scenario_outcomes = _market_outcome_flags(scenario_name)
    scenario_scope = _market_scope(scenario_name)
    for text in strings(body):
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            if (not _probability_in(probability, sentence) or not _MARKET_CUE.search(sentence)
                    or _market_outcome_flags(sentence) != scenario_outcomes):
                continue
            sentence_scope = _market_scope(sentence)
            if scenario_scope and sentence_scope != scenario_scope:
                continue
            if sentence_scope and not scenario_scope:
                continue
            return True
    return False


def _matching_market_quote(scenario: dict, history: Any) -> dict | None:
    """The newest liquid YES price for a structured contract that matches this scenario's event and scope."""
    evidence = str(scenario.get("evidence") or "")
    cited_urls = [_norm(url.rstrip(".,;!?)")) for url in re.findall(r"https?://[^\s,;|)]+", evidence, re.I)]
    cited_markets = [call for call in _cited_calls(evidence, history) if call.get("tool") == "prediction_markets"]
    market_calls = [call for call in _flatten(history) if call.get("tool") == "prediction_markets" and _ok_call(call)]
    repair_stale_url = False
    if cited_urls:
        calls = [call for call in market_calls if any(url in _call_text(call) for url in cited_urls)]
        # A stale URL can accompany a valid explicit step citation. Inspect only that cited market call, then repair the
        # URL from its result if the event, outcome and horizon still match the scenario.
        if not calls and cited_markets:
            calls = cited_markets
            repair_stale_url = True
    elif cited_markets:
        calls = cited_markets
    else:
        calls = market_calls
    matches = []
    for call in calls:
        body = call.get("full") if isinstance(call.get("full"), dict) else call.get("result")
        if not isinstance(body, dict):
            continue
        for event in body.get("events") or []:
            if not isinstance(event, dict) or (event.get("exclusive") and event.get("coherent") is not True):
                continue
            if cited_urls and not repair_stale_url and _norm(str(event.get("url") or "")) not in cited_urls:
                continue
            for market in _prediction_market_rows(event):
                if (not isinstance(market, dict) or market.get("thin") is not False
                        or not isinstance(market.get("yes"), (int, float)) or isinstance(market.get("yes"), bool)
                        or not _market_contract_matches_scenario(event, market, scenario)):
                    continue
                matches.append((str(body.get("as_of") or ""), float(market["yes"]), str(event.get("url") or "")))
    if not matches:
        return None
    newest = max(row[0] for row in matches)
    latest = [row for row in matches if row[0] == newest]
    prices = [row[1] for row in latest]
    if max(prices) - min(prices) > 0.002:
        return None
    price, url = latest[-1][1], latest[-1][2]
    return {"as_of": newest, "price": price, "url": url}


# Owner decision 2026-12-09 (round 20261209-072935, GOLD 8df665f9): Polymarket's 3.6% for "Will the U.S. invade Iran before 2027?",
# a contract settling three weeks after the data, was used as the probability over a twelve-month forecast. A price for an event
# "by" or "before" a date that falls inside the horizon is converted at a constant hazard, p_H = 1 - (1 - p) ** (H / w), and labelled
# a market probability scaled to the horizon, with both windows stated in its evidence.
HAZARD_MARK = "scaled to the horizon at a constant hazard"
# The same mission: 3.6% over 23 days stretched to 356 days at a constant hazard is 43.3%, a fifteen-fold extrapolation of a price
# for an imminent window (near-expiry long shots are priced high). A window is stretched at most four times; a shorter one keeps
# its price and the note says the market does not price the horizon.
MAX_HAZARD_STRETCH = 4.0
_BY_DATE = re.compile(r"\b(?:by|before)\b", re.I)
_SCALED = re.compile(r"market (?P<url>https?://\S+): (?P<p>[\d.]+)% by (?P<ends>\d{4}-\d{2}-\d{2}) \((?P<w>\d+) days\), "
                     + re.escape(HAZARD_MARK) + r": (?P<q>[\d.]+)% over (?P<h>\d+) days")


def _stems(text: str) -> set[str]:
    low = re.sub(r"\bu\.\s?s\.?(?=\s|$)", " us ", text.lower())
    return {w[:5] for w in re.findall(r"[a-z]{3,}", low)
            if w not in {"will", "the", "and", "before", "after", "with", "from", "president", "agreement", "what"}}


def _date(text: Any) -> "date | None":
    from datetime import date
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _horizon_end(pack: Any) -> "date | None":
    run = pack.get("run_id") if isinstance(pack, dict) else pack
    try:
        from prophet_agent.tools.fundamentals_tool import _pack_input
        d = _pack_input(run)
    except (ValueError, OSError, json.JSONDecodeError):
        return None
    fut = d.get("future_dates")
    return _date(fut[-1]) if isinstance(fut, list) and fut else None


def _short_window_price(s: dict, history: Any) -> dict | None:
    """The cited (or any) liquid prediction-market price equal to the scenario's probability, for an event by a date, with its
    window: {url, p, as_of, ends}."""
    p = s.get("probability")
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return None
    calls = [c for c in _cited_calls(str(s.get("evidence") or ""), history) if c.get("tool") == "prediction_markets"] or \
        [c for c in _flatten(history) if c.get("tool") == "prediction_markets" and _ok_call(c)]
    name = _stems(str(s.get("name") or ""))
    for call in reversed(calls):
        body = call.get("full") if isinstance(call.get("full"), dict) else call.get("result")
        if not isinstance(body, dict) or not _date(body.get("as_of")):
            continue
        for event in body.get("events") or []:
            if not isinstance(event, dict) or (event.get("exclusive") and event.get("coherent") is not True):
                continue
            for m in _prediction_market_rows(event):
                yes = m.get("yes") if isinstance(m, dict) else None
                if not isinstance(yes, (int, float)) or isinstance(yes, bool) or m.get("thin") is not False \
                        or abs(float(yes) - float(p)) > 0.0005:
                    continue
                contract = " ".join(str(x or "") for x in (event.get("title"), m.get("question"), m.get("label")))
                ends = _date(m.get("ends") or event.get("ends"))
                if ends is None or not _BY_DATE.search(contract) or len(name & _stems(contract)) < 2:
                    continue
                return {"url": str(event.get("url") or ""), "p": float(yes), "as_of": _date(body["as_of"]), "ends": ends}
    return None


def scale_market_windows(args: Any, history: Any) -> tuple[Any, list[str]]:
    """scenario_forecast arguments with each short-window market price converted to the horizon. Read from the stored history and
    the pack's own file, so a replay builds the same arguments."""
    if not isinstance(args, dict) or not isinstance(args.get("scenarios"), list):
        return args, []
    end = _horizon_end(args.get("pack"))
    if end is None:
        return args, []
    out, notes = [], []
    for s in args["scenarios"]:
        quote = None if not isinstance(s, dict) or HAZARD_MARK in str(s.get("evidence") or "") else _short_window_price(s, history)
        if quote is None or not quote["url"]:
            out.append(s)
            continue
        w, h = (quote["ends"] - quote["as_of"]).days, (end - quote["as_of"]).days
        if not 0 < w < h:
            out.append(s)
            continue
        if h / w > MAX_HAZARD_STRETCH:
            out.append(s)
            notes.append(f"{str(s.get('name'))[:60]}: the market's {100 * quote['p']:.1f}% is for {w} days (to {quote['ends']}), under a "
                         f"quarter of the forecast's {h} days, so it does not price the horizon; label it judgement and say so, "
                         "or find a contract that runs to the horizon")
            continue
        q = 1 - (1 - quote["p"]) ** (h / w)
        evidence = (f"{str(s.get('evidence') or '')[:120]}; market {quote['url']}: {100 * quote['p']:.1f}% by {quote['ends']} "
                    f"({w} days), {HAZARD_MARK}: {100 * q:.1f}% over {h} days to {end}")
        out.append({**s, "probability": round(min(q, 0.99), 4), "probability_source": "market", "evidence": evidence})
        notes.append(f"{str(s.get('name'))[:60]}: the market's {100 * quote['p']:.1f}% is for {w} days (to {quote['ends']}); over the "
                     f"forecast's {h} days at a constant hazard it is {100 * q:.1f}%")
    if out == args["scenarios"]:
        return args, notes
    return {**args, "scenarios": out}, notes


def _scaled_market_traced(s: dict, history: Any) -> bool:
    """A scenario scaled by scale_market_windows: its stated price is in a market call for that address, and its probability is
    the stated conversion."""
    m = _SCALED.search(str(s.get("evidence") or ""))
    if not m:
        return False
    p, w, h = float(m.group("p")) / 100, int(m.group("w")), int(m.group("h"))
    if w <= 0 or abs(float(s.get("probability") or 0) - min(1 - (1 - p) ** (h / w), 0.99)) > 0.002:
        return False
    url = _norm(m.group("url").rstrip(".,;)"))
    for call in _flatten(history):
        body = call.get("full") if isinstance(call.get("full"), dict) else call.get("result")
        if call.get("tool") != "prediction_markets" or not _ok_call(call) or not isinstance(body, dict):
            continue
        for event in body.get("events") or []:
            if isinstance(event, dict) and _norm(str(event.get("url") or "")) == url and any(
                    isinstance(r, dict) and isinstance(r.get("yes"), (int, float)) and abs(float(r["yes"]) - p) <= 0.0006
                    for r in _prediction_market_rows(event)):
                return True
    return False


MARKET_LABEL_STRICT = True     # owner decision 2026-12-09: an unmatched market or model label is refused, not relabelled


def stored_market_quotes(history: Any, limit: int = 6) -> list[str]:
    """The market prices the mission read, one line each (event, outcome, price, thin), newest first, for a refusal to quote."""
    out: list[str] = []
    for h in reversed(_flatten(history)):
        if _ok_result(h, "prediction_markets") is None:
            continue
        for r in (h.get("result"), h.get("full")):
            for e in (r.get("events") if isinstance(r, dict) else None) or []:
                if not isinstance(e, dict):
                    continue
                title = str(e.get("title") or e.get("question") or "")[:80]
                for m in (e.get("markets") or [])[:3]:
                    if isinstance(m, str):
                        line = f"{title}: {m[:60]}"
                    elif isinstance(m, dict):
                        name = str(m.get("outcome") or m.get("name") or m.get("question") or "")[:50]
                        yes = m.get("yes", m.get("price"))
                        line = f"{title}: {name} {yes}" + (" (thin)" if m.get("thin") else "")
                    else:
                        continue
                    if line not in out:
                        out.append(line)
                    if len(out) >= limit:
                        return out
            if out:
                break
    return out


_QUOTE_ABOVE = re.compile(r"^(?P<title>.*?):\s*(?P<label>(?:above|over|more than)\s+\$?(?P<x>\d[\d,]*(?:\.\d+)?)\s*(?:%|bp)?)\s*:\s*"
                          r"(?P<pct>\d{1,3}(?:\.\d+)?)%(?!\s*\(thin\))", re.I)


def _complement_hint(scenario: dict, quotes: list[str]) -> str:
    """When a refused 'market' probability is one minus a stored 'Above X' price, say which event that complement prices and how
    to name it. Rounds 20261210-194700, 221837 and 20261211-015003 (GOLD): "Fed pivot / rate cuts" at 0.255 was one minus Kalshi's
    'Above 4.25%: 74.5%' after the January 2027 meeting; the check accepts that complement only for a scenario named as its side
    of the contract, and the message never said so, so the lead re-finished with the same label."""
    p = scenario.get("probability")
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return ""
    for q in quotes:
        m = _QUOTE_ABOVE.match(q.strip())
        if m and abs((1 - float(m.group("pct")) / 100) - float(p)) <= 0.002:
            title = re.sub(r"\?\s*$", "", m.group("title").split(":")[0]).strip()
            label = m.group("label")
            unit = "%" if "%" in label else (" bp" if "bp" in label.lower() else "")
            subject, _, when = title.partition(" after ")
            side = f"{subject} at or below {m.group('x')}{unit}" + (f" after the {when}" if when else "")
            return (f". '{str(scenario.get('name'))[:60]}' at {p} is one minus '{label}: {m.group('pct')}%' ({title}); that "
                    f"price is for the event '{side}', not for a broader one. Name the scenario '{side}' to keep the market "
                    "label, or label it judgement")
    return ""


def check_market_probability(history: Any) -> dict | None:
    """Use a matching liquid contract or an event-scoped market statement, not a coincidentally equal figure.

    Round 20261128-125459 (AUUNEMP): "RBA cuts earlier", probability 0.25 from the "market", cited an ASX rate tracker URL
    that no call ever fetched, and the 2.6 % to 8.2 % band built on it went into the answer. Logic: the newest successful
    scenario_forecast; each 'market' probability must equal the cited YES price for its matching event, and a judgement
    probability cannot bypass a liquid contract that prices that same event."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    scenarios = [s for s in (sc.get("args") or {}).get("scenarios") or [] if isinstance(s, dict)]
    market = [s for s in scenarios if str(s.get("probability_source") or "").strip().lower() == "market"
              and not _scaled_market_traced(s, history)]
    priced_judgement = [(s, quote) for s in scenarios
                        if str(s.get("probability_source") or "").strip().lower() == "judgement"
                        if (quote := _matching_market_quote(s, history)) is not None]
    if not market and not priced_judgement:
        return None
    calls = [h for h in flat if h.get("kind") == "tool" and h.get("tool") not in _SELF and _ok_call(h)]
    loose = []
    for scenario in market:
        evidence = str(scenario.get("evidence") or "")
        cited = _cited_calls(evidence, history)
        # URLs identify calls through their request or response, but the price must be in the returned data.
        urls = [url.rstrip(".,;!?") for url in re.findall(r"https?://[^\s,;|)]+", evidence, re.I)]
        if urls:
            cited += [call for call in calls if any(_norm(url) in _call_text(call) for url in urls)]
        if not any(_result_has_market_probability(call, scenario) for call in cited):
            loose.append(scenario)
    if not loose and not priced_judgement:
        return _check("market_probability_traced", True, f"{len(market)} market probabilities cite pages this mission read")
    parts = []
    if loose:
        named = "; ".join(f"{str(s.get('name'))[:60]} ({s.get('probability')}, evidence {str(s.get('evidence'))[:90]})"
                           for s in loose[:4])
        quotes = stored_market_quotes(history)
        parts.append(f"{len(loose)} scenario probabilities labelled 'market' do not cite a fetched result with the same price, "
                     f"event and time horizon: {named}. Fetch the matching contract and take its price, or "
                     "call scenario_forecast again on the same pack with probability_source 'judgement' only when no matching "
                     "market contract exists"
                     + (". Market prices this mission read: " + "; ".join(quotes) if quotes else
                        ". No prediction_markets price was read in this mission")
                     + "".join(_complement_hint(s, quotes) for s in loose[:4]))
    if priced_judgement:
        named = "; ".join(f"{str(s.get('name'))[:60]} ({s.get('probability')} judgement; matching YES price "
                           f"{quote['price']}, {quote.get('url') or 'prediction_markets result'})"
                           for s, quote in priced_judgement[:4])
        parts.append(f"{len(priced_judgement)} scenario probabilities are labelled 'judgement' although a liquid matching "
                     f"contract exists: {named}. Use the contract's YES price with probability_source 'market'")
    return _check("market_probability_traced", False,
                  ". ".join(parts))


def scenario_market_label_refusal(scenarios: list, history: Any) -> str | None:
    """The refusal a scenario_forecast call gets before it runs when a probability labelled 'market' matches no stored price (or
    one labelled 'judgement' has a liquid matching contract), with the check's own text: the stored prices this mission read.

    Owner decision 2026-12-13 ("earlier nudge, no auto-fix"): since 11 Dec, 4 of the 16 partial panel missions stopped on
    market_probability_traced at the finish (rounds 20261213-125730 AURATE, 20261213-172324 GOLD, and two earlier), after the
    forecast and the answer were built on the label. The same check now runs at the call, on the same history, so the lead
    corrects the label with the stored price in front of it. Nothing is rewritten: a label must still match a stored price,
    and the judgement caps are untouched. A refused call is not a tool call and is not charged; the decision reads stored
    history only, so replays agree."""
    scen = [s for s in scenarios if isinstance(s, dict)]
    if not any(str(s.get("probability_source") or "").strip().lower() in ("market", "judgement") for s in scen):
        return None
    probe = [*_flatten(history), {"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": scen}, "result": {"ok": True}}]
    check = check_market_probability(probe)
    if check is None or check.get("ok"):
        return None
    return str(check.get("detail") or "")[:1500]


def scenario_model_label_refusal(scenarios: list, history: Any) -> str | None:
    """The refusal a scenario_forecast call gets before it runs when a probability labelled 'model' has no usable
    recession_probability result of this mission behind it (or a different probability), with the check's own text.

    Owner decision 2026-12-14 (call-time refusal, recommended): round 20261214-125551 (GOLD) took a 'model' probability of 0.25
    for "Fed cuts aggressively in 2027" at call time with no recession_probability call behind it; the finish check caught it
    later, but the answer had already printed the stale figure. The same check as check_model_probability now runs at the call,
    on the same stored history, so the lead either calls recession_probability first or relabels the scenario 'judgement'.
    Nothing is rewritten and the probability is not changed. A refused call is not a tool call and is not charged; the
    decision reads stored history only, so replays agree."""
    scen = [s for s in scenarios if isinstance(s, dict)]
    if not any(str(s.get("probability_source") or "").strip().lower() == "model" for s in scen):
        return None
    probe = [*_flatten(history), {"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": scen}, "result": {"ok": True}}]
    check = check_model_probability(probe)
    if check is None or check.get("ok"):
        return None
    return str(check.get("detail") or "")[:1500]


_MARKET_CUE = re.compile(r"(?<!not )(?<!no )(?<!unlike )(?<!rather than )\b(?:prediction[_ -]?markets?|futures|market[- ]implied|market pricing|priced(?: in)?|"
                         r"implied by|implied probability|polymarket|kalshi|overnight index swaps?|OIS|bookmaker)\b", re.I)
SCENARIO_LABEL_SEVERITY = "warn"       # measured on the first live rounds before it blocks, as BAND_SEVERITY was


def check_scenario_label_consistent(history: Any) -> dict | None:
    """A scenario probability labelled 'judgement' does not cite a market price as its own evidence.

    Round 20261204-123516 (SPX, GOLD): "Fed holds higher for longer, 30 %, judgement from fed-funds futures" and "market pricing /
    UBS view" carried the label judgement, so the strict-gate item "scenario probabilities from a model or market where one exists"
    could not be read from the label. Logic: the newest successful scenario_forecast; each scenario whose probability_source is
    not market or model and whose evidence names a market price (futures, priced in, implied, a prediction market, swaps or a
    bookmaker, unless negated) is listed. Advisory: label it 'market' and fetch the price (check_market_probability then traces
    it), or drop the market wording from the evidence."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    rows = [s for s in (sc.get("args") or {}).get("scenarios") or []
            if isinstance(s, dict) and str(s.get("probability_source") or "").strip().lower() not in ("market", "model")
            and _MARKET_CUE.search(str(s.get("evidence") or ""))]
    if not rows:
        return _check("scenario_label_consistent", True, "no scenario labelled judgement cites a market price", SCENARIO_LABEL_SEVERITY)
    named = "; ".join(f"{str(s.get('name'))[:50]} ({s.get('probability')}, evidence {str(s.get('evidence'))[:80]})" for s in rows[:4])
    return _check("scenario_label_consistent", False,
                  f"{len(rows)} scenario probabilities are labelled judgement while their evidence names a market price: {named}. "
                  "Fetch the price (web_fetch or market_benchmark) and label the scenario 'market' with the page as evidence, or "
                  "take the market wording out of the evidence and say the probability is a judgement", SCENARIO_LABEL_SEVERITY)


# Explicit market-direction words only. "Cuts", "rises" and similar are event words, not direction for the target, so they are
# not read here: the same word can be good news for one series and bad for another.
_BEAR_CUE = re.compile(r"(?<!not )(?<!no )\b(?:bearish|headwinds?|negative for)\b", re.I)
_BULL_CUE = re.compile(r"(?<!not )(?<!no )\b(?:bullish|tailwinds?|positive for)\b", re.I)
SCENARIO_SIGN_SEVERITY = "warn"    # advisory until a measured run says it is safe to block (as the label check was)


def check_scenario_sign_consistent(history: Any) -> dict | None:
    """A scenario's shift points the way its own evidence says the target moves.

    Round 20261211 (GOLD): a geopolitical scenario shifted +20% on a source that calls the war "a bearish input" (weight 0.011
    after caps, so a small effect; audit C3, still open in GAP_ANALYSIS_20261211). Logic: the newest successful scenario_forecast;
    a scenario whose evidence uses only bearish cues (bearish, headwind, negative for) while its shift is positive, or only
    bullish cues (bullish, tailwind, positive for) while its shift is negative, is listed. Mixed cues, negated cues and a zero
    or missing shift are not read. Advisory: the lead either fixes the sign or states why the evidence means the other way."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    rows = []
    for s in (sc.get("args") or {}).get("scenarios") or []:
        if not isinstance(s, dict):
            continue
        raw = s.get("shift_pct", s.get("shift"))
        if not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw == 0:
            continue
        text = f"{s.get('name') or ''} {s.get('evidence') or ''}"
        bear, bull = bool(_BEAR_CUE.search(text)), bool(_BULL_CUE.search(text))
        if bear == bull:
            continue
        if (bear and raw > 0) or (bull and raw < 0):
            cue = (_BEAR_CUE if bear else _BULL_CUE).search(text).group(0)
            rows.append(f"{str(s.get('name'))[:50]} (shift {raw:+g}, evidence says {cue!r})")
    if not rows:
        return _check("scenario_sign_consistent", True, "no scenario's shift runs against the market direction its evidence states",
                      SCENARIO_SIGN_SEVERITY)
    return _check("scenario_sign_consistent", False,
                  f"{len(rows)} scenario shifts run against the direction their evidence states: {'; '.join(rows[:4])}. "
                  "Check the sign of the shift against the source, or reword the evidence if the source means the other way",
                  SCENARIO_SIGN_SEVERITY)


# A citation span (roadmap item 8, Phase 2): "<12 hex of the page sha256>:<start>-<end>" for a passage, or
# "<12 hex>:table[n]:0-<rows>" for a table. Only the forms the research tools print are read.
SPAN_TOKEN = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{12}:(?:\d+-\d+|table\[\d+\]:0-\d+|data:0-\d+|row\[\d+\])(?![0-9A-Za-z])")
SPAN_SEVERITY = "warn"


def check_citation_spans(history: Any) -> dict | None:
    """A span a scenario cites names a passage or table that a successful research call printed (roadmap item 8, Phase 2).

    Logic: the newest successful scenario_forecast; every span token in its scenarios' evidence must appear in the output of a
    successful tool call of this mission. Spans are opt-in: evidence with no span token is not read, and None is returned when
    no scenario cites one. Advisory (warn): a span the tools did not print cannot be checked against the page, so the lead either
    cites a span from a result or names the step instead."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    cited: list[str] = []
    for s in (sc.get("args") or {}).get("scenarios") or []:
        if isinstance(s, dict):
            cited += SPAN_TOKEN.findall(str(s.get("evidence") or ""))
    if not cited:
        return None
    # Results only: a call's own arguments carry the evidence being checked, so they cannot show the span was printed.
    printed = " ".join(json.dumps(h.get("result"), ensure_ascii=False, default=str)
                       for h in flat if h.get("kind") == "tool" and _ok_call(h))
    # A boundary after the span: "…:1-2" must not match a printed "…:1-20".
    missing = sorted({span for span in cited if not re.search(re.escape(span) + r"(?![0-9])", printed)})
    if not missing:
        return _check("citation_span_exists", True, f"{len(set(cited))} cited span(s) are in a result the tools printed",
                      SPAN_SEVERITY)
    return _check("citation_span_exists", False,
                  f"{len(missing)} cited span(s) are not in any result this mission printed: {', '.join(missing[:4])}. "
                  "Cite a span from a web_fetch, find_in_page or web_research result, or name the step instead",
                  SPAN_SEVERITY)


def _figures(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in _NUMBER.findall(text)}


# The datasets folder of the mission being checked, set by the service while the mission runs. A row the landing calls did not
# print can then be read from the file that call landed (checked by its hash). Unset (the offline corpus check), such a row is
# left to citation_span_exists, as before.
LANDED_ROOT: ContextVar[Path | None] = ContextVar("landed_root", default=None)


def _unprinted_row_figures(flat: list, span: str) -> set[float] | None:
    """The figures in data row i of the file a landing call wrote, for a cited span "<sha12>:row[i]" the calls did not print.
    None when there is no store, no landed file with that hash, or the file no longer matches its hash."""
    root = LANDED_ROOT.get()
    if root is None:
        return None
    sha, index = span.split(":", 1)[0], int(span[span.index("row[") + 4:-1])
    landed = next((h["result"] for h in flat if h.get("kind") == "tool" and _ok_call(h)
                   and isinstance(h.get("result"), dict) and str(h["result"].get("span", "")).startswith(sha + ":data:")
                   and h["result"].get("dataset_id")), None)
    if landed is None:
        return None
    try:
        store = DatasetStore(root)
        data = store.path(landed["dataset_id"]).read_bytes()
    except (KeyError, OSError):
        return None
    if hashlib.sha256(data).hexdigest()[:12] != sha:
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if index + 1 >= len(rows):          # rows[0] is the header; data row i is rows[i + 1]
        return None
    return {f for cell in rows[index + 1] for f in _figures(str(cell))}


def check_row_values(history: Any) -> dict | None:
    """A row span a scenario cites must hold the figure its evidence states (roadmap item 8, row mapping R2).

    Logic: the newest successful scenario_forecast; each row span in its evidence is looked up in the rows the landing calls
    printed (row_spans with first_rows, last_row_span with last_row). A row whose figures the evidence states must contain one of
    them. A row the calls did not print is read from the landed file when the service has set its store (LANDED_ROOT), and
    checked by the file's hash; otherwise it is left to citation_span_exists. None when no cited row span was checked. Advisory (warn)."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    printed: dict[str, list] = {}
    for h in flat:
        if h.get("kind") != "tool" or not _ok_call(h):
            continue
        r = h.get("result")
        if not isinstance(r, dict):
            continue
        for i, span in enumerate(r.get("row_spans") or []):
            rows = r.get("first_rows") or []
            if isinstance(span, str) and i < len(rows) and isinstance(rows[i], list):
                printed[span] = rows[i]
        last = r.get("last_row_span")
        if isinstance(last, str) and isinstance(r.get("last_row"), list):
            printed[last] = r["last_row"]
    checked: list[str] = []
    wrong: list[str] = []
    for s in (sc.get("args") or {}).get("scenarios") or []:
        if not isinstance(s, dict):
            continue
        text = str(s.get("evidence") or "")
        for span in SPAN_TOKEN.findall(text):
            if not span.split(":", 1)[1].startswith("row["):
                continue
            stated = _figures(SPAN_TOKEN.sub(" ", text))
            if not stated:
                continue
            if span in printed:
                cells = {f for cell in printed[span] for f in _figures(str(cell))}
            else:
                cells = _unprinted_row_figures(flat, span)
                if cells is None:
                    continue            # no store or no file to read: citation_span_exists covers it
            checked.append(span)
            if not (stated & cells):
                wrong.append(f"{span} ({str(s.get('name'))[:40]})")
    if not checked:
        return None
    if not wrong:
        return _check("row_values_match", True, f"{len(set(checked))} cited row(s) hold the figure their evidence states", SPAN_SEVERITY)
    return _check("row_values_match", False,
                  f"{len(wrong)} cited row(s) do not hold the figure their evidence states: {', '.join(wrong[:4])}. "
                  "Cite the row that holds the figure, or state the figure the row prints", SPAN_SEVERITY)

def check_model_probability(history: Any) -> dict | None:
    """Every scenario probability labelled 'model' in the standing scenario forecast comes from a successful, usable
    recession_probability call of this mission and equals its probability (Mission 11, M11-4).

    Motivation: a 'model' label states that a model with a record produced the probability; without a check it would be a
    second word for judgement. Logic: the newest successful scenario_forecast; each 'model' scenario must cite a
    recession_probability call by step, or name the tool, and the newest such call must report usable true with a probability
    within 0.02 of the scenario's. Blocks with the scenarios that fail and the two ways to fix them. None without any."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    model = [s for s in (sc.get("args") or {}).get("scenarios") or []
             if isinstance(s, dict) and str(s.get("probability_source") or "").strip().lower() == "model"]
    if not model:
        return None
    calls = [h for h in flat if h.get("kind") == "tool" and h.get("tool") == "recession_probability" and _ok_call(h)]
    res = calls[-1]["result"] if calls else None
    usable = isinstance(res, dict) and res.get("usable") is True and isinstance(res.get("probability"), (int, float))
    bad = []
    for s in model:
        ev = str(s.get("evidence") or "")
        cites = bool(_cited_calls(ev, history)) and any(c.get("tool") == "recession_probability" for c in _cited_calls(ev, history))
        # Round 20261203-152957 (AURATE): "US recession probability 11.7% (NFCI) / 24.2% (T10Y3M)" carried the stored 0.117 of
        # the usable NFCI call and named its model, and was blocked for not writing the tool's snake_case name. The value test
        # below (within 0.02 of the call) still binds, so a phrase or a model name of the call is enough to name it.
        models = [str(k) for k in (res.get("models") or {})] if usable and isinstance(res.get("models"), dict) else []
        named = ("recession_probability" in ev.lower() or bool(re.search(r"recession[\s_-]+probabilit", ev, re.I))
                 or any(re.search(rf"\b{re.escape(k)}\b", ev) for k in models))
        p = s.get("probability")
        if not (cites or named) or not usable or not isinstance(p, (int, float)) or abs(float(p) - res["probability"]) > 0.02:
            bad.append(s)
    if not bad:
        return _check("model_probability_traced", True,
                      f"{len(model)} model probabilities equal the usable recession_probability result ({res['probability']})")
    why = ("no recession_probability call in this mission" if not calls else
           "the model is not usable (no positive walk-forward record)" if not usable else
           f"the call's probability is {res['probability']}")
    named = "; ".join(f"{str(s.get('name'))[:60]} ({s.get('probability')}, evidence {str(s.get('evidence'))[:90]})" for s in bad[:4])
    return _check("model_probability_traced", False,
                  f"{len(bad)} scenario probabilities labelled 'model' do not come from recession_probability: {named}. "
                  f"Reason: {why}. Call recession_probability and use its probability with that step as evidence, or call "
                  "scenario_forecast again with probability_source 'judgement' for these scenarios and say so in the answer")


_MARKET_EVIDENCE_REF = re.compile(
    r"\b(?:prediction[_ ]markets?|market[_ -]benchmark|polymarket|kalshi|market[- ]implied|futures|"
    r"overnight index swaps?|OIS|bookmaker)\b|https?://",
    re.I,
)


def _without_unmatched_market_evidence(evidence: Any) -> str:
    parts = re.split(r"\s*[;,]\s*", str(evidence or ""))
    kept = [part.strip() for part in parts if part.strip() and not _MARKET_EVIDENCE_REF.search(part)]
    if kept:
        return "; ".join(kept)[:300]
    # A market call can still be the source for a scenario's shift mechanism after its unmatched price claim is removed.
    # Keep just the fetched-result citation, and only as a fallback when there is no independent source for the shift.
    refs = []
    for part in parts:
        match = re.search(r"\b(?:prediction[_ -]?markets?|market[_ -]?benchmark|web[_ -]?fetch|web[_ -]?research)\s+step\s+\d+\b",
                          part, re.I)
        if match:
            refs.append(match.group(0))
        else:
            url = re.search(r"https?://[^\s,;|)]+", part, re.I)
            if url:
                refs.append(url.group(0).rstrip(".,;!?)"))
    return "; ".join(dict.fromkeys(refs))[:300]


def _with_matching_market_url(evidence: Any, url: str) -> str:
    text = str(evidence or "")
    text = re.sub(r"\s*,?\s*event\s+url\s+https?://[^\s,;|)]+", "", text, flags=re.I)
    text = re.sub(r"https?://[^\s,;|)]+", "", text)
    text = re.sub(r"\s*[;,]\s*", "; ", text).strip(" ;,")
    return ((text + "; ") if text else "") + url[:300]


def _replace_market_probability_rationale(why: Any, old: Any, new: float) -> str:
    text = str(why or "")
    if not isinstance(old, (int, float)) or isinstance(old, bool):
        return text
    old_pct, new_pct = f"{100 * float(old):g}", f"{100 * float(new):g}"
    pattern = re.compile(rf"(?<![\d.]){re.escape(old_pct)}(?P<suffix>\s*(?:%|percent|per\s+cent))", re.I)
    return pattern.sub(lambda match: f"{new_pct}{match.group('suffix')}", text)


def _reconcile_market_probability_rationale(why: Any, old: Any, new: float) -> str:
    """Keep market rationale only when its stated probability agrees with the matching YES quote."""
    text = _replace_market_probability_rationale(why, old, new)
    new_pct = f"{100 * new:g}"
    pct = r"\d+(?:\.\d+)?\s*(?:%|percent|per\s+cent)"
    claim = re.compile(rf"(?:chance|probability|likelihood)(?:\s+of)?\s+(?P<pct_a>{pct})|(?P<pct_b>{pct})\s+(?:chance|probability|likelihood)\b", re.I)
    parts = re.split(r"(?<=[.!?])\s+|;\s*", text.strip())
    kept = []
    for part in parts:
        if not part.strip():
            continue
        if not _MARKET_CUE.search(part):
            kept.append(part.strip())
            continue
        matches = list(claim.finditer(part))
        if not matches:
            kept.append(part.strip())
            continue
        reconciled = part
        for match in reversed(matches):
            group = "pct_a" if match.group("pct_a") else "pct_b"
            raw = match.group(group)
            if not _probability_in(new, raw):
                reconciled = reconciled[:match.start(group)] + f"{new_pct}%" + reconciled[match.end(group):]
        kept.append(reconciled.strip())
    return "; ".join(kept)


def _without_unmatched_market_claims(why: Any) -> str:
    parts = re.split(r"(?<=[.!?])\s+|;\s*", str(why or "").strip())
    kept = [part.strip() for part in parts if part.strip() and not _MARKET_CUE.search(part)]
    return "; ".join(kept) or "No matching market probability was retrieved for this event and horizon; this is a judgement."


def market_source_fix(history: Any, force: bool = False) -> dict | None:
    """Align a scenario with a matching liquid market; keep only event-scoped direct quotes without one.

    Round 20261201-024556 (SPX): a Fed-cuts scenario carried 25% labelled 'market' with no page behind it, the check said so, and
    the mission ended partial. When no matching contract exists the probability is judgement. Round 20261205-204036 (AURATE): a
    15% scenario naming the exact December 2026 RBA hike contract was changed to judgement after the check found its liquid YES
    price was 1.25%. A matching contract now supplies the probability instead of being discarded."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None or not isinstance(sc.get("args"), dict):
        return None
    scen = [dict(x) if isinstance(x, dict) else x for x in sc["args"].get("scenarios") or []]
    changed = False
    for x in scen:
        if not isinstance(x, dict):
            continue
        ev = str(x.get("evidence") or "")
        source = str(x.get("probability_source") or "judgement").strip().lower()
        quote = _matching_market_quote(x, history)
        if quote is not None and source in ("market", "judgement"):
            price = quote["price"]
            old_probability = x.get("probability")
            if (source != "market" or not isinstance(x.get("probability"), (int, float))
                    or isinstance(x.get("probability"), bool) or abs(float(x["probability"]) - price) > 0.002):
                x["probability_source"], x["probability"], changed = "market", price, True
            old_why = str(x.get("why") or "")
            new_why = _reconcile_market_probability_rationale(old_why, old_probability, price)
            if new_why != old_why:
                x["why"], changed = new_why, True
            url = quote.get("url")
            if url:
                corrected = _with_matching_market_url(ev, url)
                if corrected != ev:
                    x["evidence"], changed = corrected, True
            continue
        if source != "market":
            continue
        if any(_result_has_market_probability(call, x) for call in _cited_calls(ev, history)):
            continue
        # Owner decision 2026-12-09 (audit): a 'market' probability must match a price the mission stored, or the call is
        # refused with the stored prices (check_market_probability). It is no longer relabelled judgement here: GOLD f41a3d9d
        # sent "Fed funds above 4.00%" as market 0.25 when the contract read 0.97, and the quiet relabel hid the mismatch.
        if MARKET_LABEL_STRICT and not force:
            continue
        x["probability_source"], changed = "judgement", True
        x["evidence"] = _without_unmatched_market_evidence(ev)
        if len(str(x["evidence"]).strip()) < 6:
            # Round 20261207-002346 (GOLD): the only evidence was a Kalshi "Recession this year?" price for an event written as
            # "within 2027". Dropping it left no evidence, scenario_forecast refused the demoted scenario ("evidence must name
            # the tool output"), the harness's own call failed and the mission ended on the unmatched market label.
            x["evidence"] = "no market contract prices this event; the prediction_markets results read this mission match none"
        x["why"] = _without_unmatched_market_claims(x.get("why"))
    if not changed:
        return None
    fixed = _fitted({**sc["args"], "scenarios": scen}, history)
    if any(isinstance(h.get("args"), dict) and _same_call(h["args"], fixed) for h in flat
           if h.get("kind") == "tool" and h.get("tool") == "scenario_forecast"):
        return None
    return fixed


def market_fix_hint(history: Any) -> str:
    """The corrected scenario_forecast call, shown to the lead with a refused market label; empty when no label is refused.

    Round 20261210-112931 (GOLD 767aa4e2, SPX affbc20d): the lead labelled "Fed pauses/cuts" 'market' at 0.15 from a Kalshi
    contract about a different event, was refused five times in words ("relabel it judgement at 0.10 or fetch the contract"),
    and answered finish every time without sending a call. Owner decision 2026-12-10: the refusal stays (the harness does not
    relabel), and it carries the call that fits, so the lead copies it rather than composing it. The text only describes the
    call; the lead still sends it."""
    if MARKET_LABEL_STRICT is not True or check_market_probability(history) is None:
        return ""
    fixed = market_source_fix(history, force=True)
    if not isinstance(fixed, dict):
        return ""
    args = {k: v for k, v in fixed.items() if not str(k).startswith("_")}
    text = json.dumps(args, separators=(",", ":"), ensure_ascii=False, default=str)
    if len(text) > 2400:
        scen = [{k: x.get(k) for k in ("name", "probability", "probability_source") if k in x}
                for x in args.get("scenarios") or [] if isinstance(x, dict)]
        text = json.dumps({"pack": args.get("pack"), "scenarios": scen, "note": "the other fields stay as in your last call"},
                          separators=(",", ":"), ensure_ascii=False, default=str)
    return ("A scenario_forecast call that fits the check (a 'market' scenario no stored price matches is sent as 'judgement', "
            "its probability inside the caps; send it, or fetch the contract that prices the event): " + text)


def _fitted(args: dict, history: Any) -> dict:
    """Mission 20: a scenario the harness relabels judgement keeps its probability only within the judgement caps and the
    divergence budget; the stored call carries the probabilities applied."""
    from prophet_agent.runtime.driver_quality import adopted_driver_ids
    from prophet_agent.tools.fundamentals_tool import fit_scenario_args
    return fit_scenario_args(args, set(adopted_driver_ids(history)))


def _same_call(a: dict, b: dict) -> bool:
    return ({k: v for k, v in a.items() if k not in ("_tested", "_fit")}
            == {k: v for k, v in b.items() if k not in ("_tested", "_fit")})


def model_probability_fix(history: Any) -> dict | None:
    """The newest scenario_forecast arguments with each 'model' probability set to the recession_probability call's, when that
    is the only thing wrong with them; None when nothing needs it, the model is not usable, or the fix is not mechanical.

    Round 20261130-232113 (AUUNEMP): the lead typed 0.15 for a scenario labelled 'model' citing a call that returned 0.109. The
    check said so three times with the two ways to fix it; the lead called recession_probability again and never re-ran the
    scenarios, and the mission ended partial. The probability to use is the call's own, so the harness makes the call."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None or not isinstance(sc.get("args"), dict):
        return None
    scen = [dict(x) for x in sc["args"].get("scenarios") or [] if isinstance(x, dict)]
    calls = [h for h in flat if h.get("kind") == "tool" and h.get("tool") == "recession_probability" and _ok_call(h)]
    res = calls[-1]["result"] if calls else None
    usable = isinstance(res, dict) and res.get("usable") is True and isinstance(res.get("probability"), (int, float))
    target, changed = (float(res["probability"]) if usable else 0.0), False
    for x in scen:
        if str(x.get("probability_source") or "").strip().lower() != "model":
            continue
        ev = str(x.get("evidence") or "")
        cites = any(c.get("tool") == "recession_probability" for c in _cited_calls(ev, history)) or "recession_probability" in ev.lower()
        # Round 20261201-203335 (GOLD): "Geopolitical escalation", 0.25 labelled 'model', its evidence a risk-regime event study
        # and a price: no validated probability model produced it. The label it can honestly carry is the default, judgement.
        if not cites and not re.search(r"\brecession\b", str(x.get("name") or ""), re.I):
            if MARKET_LABEL_STRICT:          # owner decision 2026-12-09: refused by check_model_probability, not relabelled
                continue
            x["probability_source"], changed = "judgement", True
            continue
        if not usable:
            continue
        # Round 20261201-064721 (VNUNEMP): "Global recession (US-led)", labelled 'model' with 0.15 and evidence naming a Fed
        # projection, never cited the call, so the fix skipped it and the check held the mission. A recession scenario labelled
        # 'model' is the recession model's.
        cites = cites or bool(re.search(r"\brecession\b", str(x.get("name") or ""), re.I))
        p = x.get("probability")
        if cites and isinstance(p, (int, float)) and abs(float(p) - target) > 0.02:
            x["probability"], changed = round(target, 3), True
    if not changed or sum(float(x.get("probability") or 0) for x in scen) > 1.0:
        return None
    fixed = _fitted({**sc["args"], "scenarios": scen}, history)
    if any(isinstance(h.get("args"), dict) and _same_call(h["args"], fixed) for h in flat
           if h.get("kind") == "tool" and h.get("tool") == "scenario_forecast"):
        return None                                  # already tried: the lead is left with the check's own message
    return fixed


_SOURCE_ID = re.compile(r"\bS(\d{1,3})\b")


def _source_ids(texts: list[str]) -> set[str]:
    """Research source ids ("s12") that a call of this mission printed as the id of a page it read (``"id": "S12"``)."""
    return {f"s{m.group(1)}" for t in texts for m in re.finditer(r'"id":\s*"s(\d{1,3})"', t)}


def _cites_read_source(evidence: str, texts: list[str]) -> bool:
    """True when the evidence names a research source id (S12) that a call of this mission read.

    Round 20261203-192856 (GOLD): "web_research S12, S16 (321t in Q3 2026)" named two pages the sub-agent had fetched (S12 is
    thefintechtimes.com, S16 upstox.com), the form every answer cites sources in, and the trace took it for nothing because a
    three-character id is under the six-character floor of the text match. An id that no call printed still traces to nothing."""
    ids = _source_ids(texts)
    return any(f"s{m.group(1)}" in ids for m in _SOURCE_ID.finditer(evidence or ""))


def check_scenarios_traced(answer: str, history: Any) -> dict | None:
    """Every scenario in the standing scenario forecast traces its shift to a call, and judgement probabilities are called
    judgement in the answer (Mission 10, M10-6).

    Motivation: scenario shifts set by hand moved delivered ranges with nothing behind them (the M10 ledger audit). Logic:
    the newest successful scenario_forecast; each scenario's evidence must be traced (_traced) to the text of a call that is
    not the model's own record; when any probability is 'judgement' (the default), the answer must use the word judgement
    (or judgment). None without a scenario forecast."""
    flat = _flatten(history)
    sc = next((h for h in reversed(flat) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
    if sc is None:
        return None
    scen = [s for s in (sc.get("args") or {}).get("scenarios") or [] if isinstance(s, dict)]
    if not scen:
        return None
    texts = [_call_text(h) for h in flat
             if h.get("kind") == "tool" and h.get("tool") not in _SELF and not h.get("error")]
    loose = [s for s in scen if not s.get("path_of") and not _traced(str(s.get("evidence") or ""), texts)
             and not _cited_calls(str(s.get("evidence") or ""), history)
             and not _cites_read_source(str(s.get("evidence") or ""), texts)]
    judged = [s for s in scen if str(s.get("probability_source") or "judgement").strip().lower() not in ("market", "model")]
    unlabelled = bool(judged) and bool(answer) and not re.search(r"\bjudge?ments?\b", answer, re.I)
    if not loose and not unlabelled:
        return _check("scenarios_traced", True, f"{len(scen)} scenarios trace their shifts to calls of this mission")
    parts = []
    if loose:
        parts.append(f"{len(loose)} scenario shifts cite nothing a call of this mission returned: "
                     + "; ".join(f"{str(s.get('name'))[:60]} (evidence {str(s.get('evidence'))[:80] or 'none'})"
                                 for s in loose[:4])
                     + ". Take each shift from a fetched page, a market price or a model (path_of), and cite it")
    if unlabelled:
        parts.append(f"{len(judged)} scenario probabilities are judgement, not market prices; say so in the answer "
                     "(the word 'judgement') beside them")
    return _check("scenarios_traced", False, ". ".join(parts))


def returned_sources(history: Any, limit: int = 8) -> str:
    """The URLs a successful call of this mission printed or was asked for, in order, for a refusal to name them."""
    flat = _flatten(history)
    raw = [json.dumps({"args": h.get("args") or {}, "body": h.get("full") if isinstance(h.get("full"), dict) else h.get("result")},
                      default=str)
           for h in flat if h.get("kind") == "tool" and h.get("tool") not in _SELF and not h.get("error")]
    seen: list[str] = []
    for t in raw:
        for m in re.finditer(r"https?://[^\s\"'<>\])]+", t or ""):
            url = m.group(0).rstrip(".,;")
            if url not in seen:
                seen.append(url)
            if len(seen) >= limit:
                break
        if len(seen) >= limit:
            break
    return "; ".join(seen) if seen else "none yet: fetch a source first (web_fetch or download_web_data), then cite it"


def driver_evidence_refusal(findings: Any, history: Any) -> str | None:
    """The refusal a driver_map record call gets before it runs when a finding cites evidence no call of this mission printed.

    Round 20261207-141948 (AURATE 2ef96a03, GOLD 80b56279): the dimension researchers recorded findings citing rba.gov.au and
    fred.stlouisfed.org pages they had not fetched. driver_state dropped those findings after the call, so the dimension stayed
    uncovered and both missions ended partial. The predicate is the one driver_state uses (_traced), so a refused finding is
    exactly one that would have been dropped (both use _finding_traced)."""
    flat = _flatten(history)
    calls = [h for h in flat if h.get("kind") == "tool" and h.get("tool") not in _SELF
             and _ok_result(h, str(h.get("tool"))) is not None]
    texts = [_call_text(h) for h in calls]
    if not isinstance(findings, list):
        return None
    loose = [f for f in findings if isinstance(f, dict) and str(f.get("evidence") or "").strip()
             and not _finding_traced(str(f.get("evidence")), texts, history)]
    if not loose:
        return None
    failed = failed_addresses(history)
    dead = []
    for f in loose:
        for url in re.findall(r"https?://[^\s\"'<>)\]]+", str(f.get("evidence") or "")):
            note = failed.get(url.rstrip(".,;/"))
            if note and url not in [d[0] for d in dead]:
                dead.append((url.rstrip(".,;"), note))
    # Round 20261212-212535 (AURATE): a researcher guessed an RBA speech address that answered HTTP 404, the lead cited it, and
    # this refusal told it to fetch the page first, which the fetch guard refuses for a dead address. The lead alternated
    # between the two refusals until the stall rule ended the mission partial. An address that failed is named as one that
    # cannot be cited, and the way out is a returned source or leaving the finding out.
    gone = ("" if not dead else " " + "; ".join(f"{u} cannot be cited: it {n} in this mission and is not fetched again"
                                                 for u, n in dead[:3])
            + ". Cite a source below for that family instead, or leave the finding out of this record.")
    return (f"{len(loose)} finding{'s' if len(loose) > 1 else ''} cite{'' if len(loose) > 1 else 's'} evidence no call of this "
            "mission printed: " + "; ".join(f"{str(f.get('family'))[:40]} ({str(f.get('evidence'))[:80]})" for f in loose[:4])
            + "." + gone + (" Record only sources a call of this mission returned: fetch the page first (web_fetch or "
                            "download_web_data), then cite its URL." if len(dead) < len(loose) else "")
            + " Sources this mission returned: " + returned_sources(history))


def failed_addresses(history: Any) -> dict[str, str]:
    """Addresses a fetch of this mission (sub-agents included) failed on, without a trailing slash, with what happened
    ("answered HTTP 404"). Read from stored results only, so a replay names the same ones."""
    out: dict[str, str] = {}
    for h in _flatten(history):
        if h.get("kind") != "tool" or h.get("tool") not in ("web_fetch", "download_web_data"):
            continue
        url = str((h.get("args") or {}).get("url") or "").rstrip("/") if isinstance(h.get("args"), dict) else ""
        if not url:
            continue
        res = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
        text = str(h.get("error") or "") + " " + (str(res.get("note") or "") if isinstance(res, dict) and res.get("ok") is False else "")
        if m := re.search(r"HTTP (4\d\d|5\d\d)", text):
            out.setdefault(url, f"answered HTTP {m.group(1)}")
    return out


def scenario_evidence_refusal(scenarios: list, history: Any) -> str | None:
    """The refusal a scenario_forecast call gets before it runs when a shift cites nothing this mission returned.

    Round 20261207-131450 (GOLD 5a07c4e9): three scenario_forecast calls cited kalshi.com, matteoiacoviello.com and
    biznes.pap.pl, which no call of the mission had fetched, and the check that asks for a trace (``check_scenarios_traced``)
    ran only at finish, after the lead had built the forecast on them. The same predicates now run at the call, and the
    refusal names the sources the mission did return, so the planner can cite one of those or fetch the source first.
    A refused call is not a tool call and is not charged; the decision reads stored history only, so replays agree."""
    flat = _flatten(history)
    texts = [_call_text(h) for h in flat
             if h.get("kind") == "tool" and h.get("tool") not in _SELF and not h.get("error")]
    loose = [s for s in scenarios if isinstance(s, dict) and not s.get("path_of")
             and not _traced(str(s.get("evidence") or ""), texts)
             and not _cited_calls(str(s.get("evidence") or ""), history)
             and not _cites_read_source(str(s.get("evidence") or ""), texts)]
    if not loose:
        return None
    returned = returned_sources(history)
    return (f"{len(loose)} scenario shift{'s' if len(loose) > 1 else ''} cite nothing a call of this mission returned: "
            + "; ".join(f"{str(s.get('name'))[:60]} (evidence {str(s.get('evidence'))[:80] or 'none'})" for s in loose[:4])
            + ". Cite a source a call of this mission returned, a run id, a market price (probability_source market) or a "
            "step (for example 'web_research step 12'), or fetch the source first. Sources this mission returned: " + returned)


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
           "december")


def _date_forms(day: str) -> list[str]:
    """Ways an answer can name the period that ends or contains ``day`` (YYYY-MM-DD): 2024-12, December 2024, Dec 2024,
    Q4 2024, 2024-Q4, 2024Q4."""
    y, m = int(day[:4]), int(day[5:7])
    q = (m - 1) // 3 + 1
    name = _MONTHS[m - 1]
    return [day[:7], f"{name} {y}", f"{name[:3]} {y}", f"q{q} {y}", f"{y}-q{q}", f"{y}q{q}", f"{y} q{q}", day]


NEWER_SERIES_DAYS = 92      # an official series ending more than this after the forecast's data is newer data left unused


def _period_start(text: str) -> str | None:
    """YYYY-MM-DD for a period label: 2026-Q3 -> 2026-07-01, 2026-11 -> 2026-11-01, a date as itself."""
    t = str(text or "").strip()
    if m := re.fullmatch(r"(\d{4})-?Q([1-4])", t):
        return f"{m.group(1)}-{3 * int(m.group(2)) - 2:02d}-01"
    if re.fullmatch(r"\d{4}-\d{2}", t):
        return t + "-01"
    return t[:10] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t[:10]) else None


def check_newest_series(history: Any) -> dict | None:
    """The forecast is made from the newest series of its target the mission holds.

    Round 20261130-101126 (VNUNEMP): official_series assembled the statistics office's quarterly rate to 2026-Q3 (2.2178);
    the planner then looked for a monthly series, downloaded ILOSTAT's 15-and-over rate ending 2024-Q4 (1.452) and forecast
    that, so the answer's "latest" was two years old and its first eight quarters were already past. Logic: with a
    successful official_series result whose last period starts more than NEWER_SERIES_DAYS after the newest forecast's last
    observation, the finish is held: forecast from that series (its saved file), or say why it is not the target."""
    import datetime as _dt
    fc = None
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            fc = full.get("forecast") if isinstance(full, dict) else None
            break
    if not isinstance(fc, dict) or not isinstance(fc.get("last_observed"), dict):
        return None
    used = _period_start(str(fc["last_observed"].get("date") or ""))
    if not used:
        return None
    newest = None
    for h in _flatten(history):
        r = _ok_result(h, "official_series")
        if not isinstance(r, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else r
        end = _period_start(str(full.get("last") or ""))
        if end and (newest is None or end > newest[0]):
            vals = full.get("values") if isinstance(full.get("values"), list) else []
            last_v = vals[-1].get("value") if vals and isinstance(vals[-1], dict) else None
            newest = (end, full.get("label") or full.get("series"), full.get("last"), last_v, full.get("source"))
    if newest is None:
        return None
    gap = (_dt.date.fromisoformat(newest[0]) - _dt.date.fromisoformat(used)).days
    if gap <= NEWER_SERIES_DAYS:
        return _check("forecast_uses_newest_series", True, f"the forecast's data ends {used}; the newest official series "
                      f"ends {newest[2]}")
    src = newest[4] if isinstance(newest[4], dict) else {}
    where = f" (saved as {src.get('file')} in run {src.get('run_id')})" if src.get("file") else ""
    return _check("forecast_uses_newest_series", False,
                  f"the forecast's data ends {used}, but official_series holds {newest[1]} to {newest[2]}"
                  + (f" ({newest[3]})" if newest[3] is not None else "") + f"{where}, {gap} days newer. Forecast from "
                  "that series (backtest_series and forecast_report with it as the source), or, if it is not the measure "
                  "asked for, say which measure the goal needs and why")


def check_data_fresh(answer: str, history: Any, today: str | None = None) -> dict | None:
    """When the data ends two or more forecast periods before today, the answer names when the data ends.

    Round 20261128-125459 (VNUNEMP): the quarterly series ended in 2024-Q4, so 7 of its 15 "next two years" periods were
    already over on the run date; the answer labelled its table 2023-Q4 to 2025-Q3 and never said the data stopped in
    2024. A reader takes such a table for a forecast of the future. Logic: the newest forecast_report record's last
    observed date and its future dates; when at least two future dates are on or before today, the answer must name the
    data's last period (2024-12, December 2024, Q4 2024 ...). Blocks with the count and the fix; looking for newer data
    first is part of the fix."""
    import time as _time
    rec = None
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else h.get("result")
            rec = full.get("forecast") if isinstance(full, dict) else None
            break
    if not isinstance(rec, dict) or not isinstance(rec.get("last_observed"), dict):
        return None
    last = str(rec["last_observed"].get("date") or "")[:10]
    future = [str(d)[:10] for d in rec.get("future_dates") or [] if isinstance(d, str)]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", last) or not future:
        return None
    now = today or _time.strftime("%Y-%m-%d")
    past = [d for d in future if d <= now]
    if len(past) < 2:
        return None
    low = re.sub(r"\s+", " ", (answer or "").lower().replace("*", ""))
    if any(f in low for f in _date_forms(last)):
        return _check("data_end_stated", True, f"the answer says the data ends {last}; {len(past)} forecast periods are past")
    return _check("data_end_stated", False,
                  f"the data ends on {last}, so {len(past)} of the {len(future)} forecast periods ({past[0]} to {past[-1]}) "
                  f"are already over on {now}. First look for newer data (the publisher's latest release) and forecast "
                  "from it; if there is none, say in the answer when the data ends, label those periods as estimates of "
                  "periods already past (not a forecast), and use the forecast record's own dates for every row")


def _alias(name: str) -> re.Pattern:
    words = [w for w in re.split(r"[_\s]+", name.lower()) if w]
    return re.compile(r"\b" + r"[\s_-]*".join(re.escape(w) for w in words) + r"\b", re.I)


def check_combination_stated(answer: str, history: Any) -> dict | None:
    """When the pack draws the backtest-weighted combination, the answer says so and gives the leading weights.

    Motivation (Mission 10, owner decision 2026-11-28, "earn it on backtest"): a combined centre whose weights stay inside
    the tool reads like any other line; the reader must see which models carry it. Logic: with a successful forecast_report
    whose centre is the combination, the answer must name the candidate with the largest weight and state its weight (as a
    share or a percentage). None without such a pack or without an answer."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if not isinstance(r, dict):
            continue
        comb = r.get("combination")
        if not isinstance(comb, dict) or not isinstance(comb.get("weights"), dict) or not comb["weights"]:
            return None
        top, w = max(comb["weights"].items(), key=lambda kv: kv[1])
        named = bool(_alias(str(top)).search(answer)) or (str(top).startswith("timesfm") and "timesfm" in answer.lower())
        if named and (_stated(answer, float(w)) or _stated(answer, 100 * float(w))):
            return _check("combination_stated", True, f"the answer names the leading candidate ({top}) and its weight")
        return _check("combination_stated", False,
                      f"the forecast drawn is the backtest-weighted combination, led by {top} at weight {float(w):.2f} "
                      f"({', '.join(f'{k} {float(v):.2f}' for k, v in sorted(comb['weights'].items(), key=lambda kv: -kv[1])[:4])}"
                      "). Say that the line is a combination, give these weights and the backtest scores beside them, and "
                      "say what the low-weight candidates imply for the range")
    return None


_BETTER = re.compile(r"\b(?:beat|beats|beating|outperform\w*|better than|improv\w* (?:on|over|upon)|gains? (?:on|over|against)|"
                     r"lower (?:error|interval score|wis|loss) than|ahead of)\b", re.I)
_WORSE = re.compile(r"\b(?:not|no|worse|trail\w*|los(?:e|es|ing|t)\b|behind|underperform\w*|higher (?:error|interval score|wis)|"
                    r"fail\w*|short of|did not|does not)\b", re.I)


def _combination_overclaims(answer: str, history: Any) -> tuple[list[tuple[str, str, float]], bool]:
    """(sentence, comparison label, backtest gain) for each sentence that claims the combination beats a comparison it lost or
    tied, and whether a combination comparison was found at all (False: nothing to check)."""
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if not isinstance(r, dict):
            continue
        comb = r.get("combination")
        cb = comb.get("gains") if isinstance(comb, dict) else None
        if not isinstance(cb, dict):
            return [], False
        rows = [("equal weights", re.compile(r"\bequal[\s-]*weight", re.I), cb.get("vs_equal_wis_pct")),
                ("the best candidate so far", re.compile(r"\bbest[\s-]+(?:\w+[\s-]+)?so[\s-]+far", re.I),
                 cb.get("vs_best_so_far_wis_pct"))]
        if cb.get("best_single"):
            name = str(cb["best_single"])
            pat = re.compile(r"\btimes\s*fm\b", re.I) if name.lower().startswith("timesfm") else _alias(name)
            rows.append((name, pat, cb.get("vs_best_single_wis_pct")))
        sentences = re.split(r"(?<=[.;!?])\s+|\n+", answer)
        wrong: list[tuple[str, str, float]] = []
        for label, pat, gain in rows:
            if not isinstance(gain, (int, float)) or gain > 0:
                continue
            for sent in sentences:
                if pat.search(sent) and _BETTER.search(sent) and not _WORSE.search(sent):
                    wrong.append((sent.strip(), label, float(gain)))
                    break
        # Round 20261130-163155 (AURATE): "was adopted because it improved on any single method" names no comparison, so
        # it passed this check's patterns while claiming a gain over every candidate; a claim over "any single" method fails
        # when the best single candidate beat the combination.
        gb = cb.get("vs_best_single_wis_pct")
        if isinstance(gb, (int, float)) and gb <= 0:
            for sent in sentences:
                if re.search(r"\b(?:any|every|each|all)\s+(?:single|individual|one)\s+(?:method|model|candidate|forecaster)", sent, re.I) \
                        and _BETTER.search(sent) and not _WORSE.search(sent) and sent.strip() not in {w[0] for w in wrong}:
                    wrong.append((sent.strip(), "the best single candidate", float(gb)))
        return wrong, True
    return [], False


def check_combination_claims(answer: str, history: Any) -> dict | None:
    """A sentence that says the combination beats equal weights, the best candidate so far or the best single candidate
    agrees with the sign of that comparison in the backtest.

    Motivation: the audit of round 20261128-173823 found AURATE's answer saying the combination "beats TimesFM by 9.1%"
    when the backtest had it 12.95% worse than TimesFM (9.1% was against the best candidate so far), and "beats equal
    weights by 0.4%" when it was 0.41% worse. Logic: from the newest combination forecast_report, each comparison with a
    gain of zero or less; a sentence that names that comparison (equal weights; best so far; the best single's name) with a
    word of improvement and no word of shortfall fails. None without a combination or an answer."""
    if not answer:
        return None
    wrong, found = _combination_overclaims(answer, history)
    if not found:
        return None
    if not wrong:
        return _check("combination_claims", True, "the answer's comparisons of the combination agree with the backtest")
    return _check("combination_claims", False,
                  "these sentences claim the combination does better than a comparison it lost or tied on the backtest: "
                  + "; ".join(f"'{s[:120]}' (against {lb} the backtest gain was {g:+.2f}%)" for s, lb, g in wrong[:3])
                  + ". State each comparison with its sign as combination_check gives it")


def drop_combination_claims(answer: str, history: Any) -> str:
    """The answer without the sentences that overclaim the combination (the code-written comparison sentence states each
    comparison with its sign). A list item left empty is removed."""
    wrong, _ = _combination_overclaims(answer, history)
    for sent, _label, _gain in wrong:
        answer = answer.replace(sent, "", 1)
    return re.sub(r"(?m)^\s*[-*]\s*$\n?", "", answer)


_LIFT_CLAUSE = re.compile(
    r"[ \t]*[(\u2014\u2013-]+[ \t]*(?:lifting|raising|moving|shifting|taking|lifts|raises|moves|shifts|takes)\b[^()\n]{0,80}?"
    r"\bfrom\s+~?[$\u00a3\u20ac]?\d[\d,]*(?:\.\d+)?%?\s+(?:up\s+)?to\s+~?[$\u00a3\u20ac]?\d[\d,]*(?:\.\d+)?%?[^()\n]{0,40}?\)?", re.I)


def drop_derived_lift(answer: str, history: Any) -> str:
    """The answer without a "(lifting the centre from ~$X to $Y)" clause after a scenario forecast.

    Motivation (live round 20261130-163155, GOLD): the composer subtracted the printed weighted shift (+114) from the printed
    scenario median (4,670) and wrote the result (~4,556) as the base centre, which the tool had printed as 4,542; the figure
    was unverified and wrong. Logic: with a successful scenario_forecast in the history, the parenthetical that restates a
    base-to-adjusted move is removed; the scenario table and the printed shift state it. Text without one is unchanged."""
    if not answer or not any(isinstance(_ok_result(h, "scenario_forecast"), dict) for h in _flatten(history)):
        return answer
    return _LIFT_CLAUSE.sub("", answer)


def check_calibration_stated(answer: str, history: Any) -> dict | None:
    """When the pack draws the combination, the answer says how its band did on the backtest (M10-7).

    Motivation (Mission 10, M10-7): a range is only as good as its record; the reader needs to know whether past bands held
    80 per cent of outcomes. Logic: with a successful combination forecast_report whose band carries a calibration, the
    answer must state the 10-90 coverage on the backtest, or the shares below the 10th and above the 90th percentile. When
    the band was widened, the answer must also say so ("widen"). None without such a pack or without an answer."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if not isinstance(r, dict):
            continue
        comb = r.get("combination")
        band = comb.get("band") if isinstance(comb, dict) else None
        cal = band.get("calibration") if isinstance(band, dict) else None
        if not isinstance(cal, dict) or not cal.get("points"):
            return None
        cov = band.get("coverage_scored")
        cov_ok = isinstance(cov, (int, float)) and (_stated(answer, 100 * float(cov)) or _stated(answer, float(cov)))
        tails_ok = all(isinstance(cal.get(k), (int, float)) and _stated(answer, 100 * float(cal[k]))
                       for k in ("below_p10", "above_p90"))
        widened_ok = not band.get("widened") or "widen" in answer.lower()
        if (cov_ok or tails_ok) and widened_ok:
            return _check("calibration_stated", True, "the answer states how the band did on the backtest")
        return _check("calibration_stated", False,
                      f"the combination's 10-90 band held {float(cov or 0):.0%} of outcomes on the backtest "
                      f"({cal['below_p10']:.0%} below the 10th percentile, {cal['above_p90']:.0%} above the 90th; "
                      f"{cal.get('reading')})" + ("; it was widened tail by tail for that" if band.get("widened") else "")
                      + ". State this beside the range")
    return None


def check_risk_stated(answer: str, history: Any) -> dict | None:
    """When risk_regime ran, the answer states today's reading of the registered risk index (Mission 10 batch 2).

    Motivation (owner review 2026-11-28): forecasts must account for political, geopolitical and policy risk, and the reader
    must see where that risk stands and what it did to the forecast. Logic: with a successful risk_regime result, the answer
    must name the index family (policy uncertainty, EPU, geopolitical risk or GPR) and state its value or its percentile
    (as a percentage or a share). None without such a result or an answer."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "risk_regime")
        if not isinstance(r, dict):
            continue
        today = r.get("today") if isinstance(r.get("today"), dict) else None
        if not today:
            return None
        named = bool(re.search(r"policy[- ]uncertainty|\bEPU\b|geopolitical|\bGPR\b", answer, re.I))
        pct, val = today.get("percentile_10y"), today.get("value")
        stated = ((isinstance(pct, (int, float)) and (_stated(answer, 100 * float(pct)) or _stated(answer, float(pct))))
                  or (isinstance(val, (int, float)) and _stated(answer, float(val))))
        if named and stated:
            return _check("risk_stated", True, "the answer states the risk regime with its reading")
        return _check("risk_stated", False,
                      f"{today.get('label')} stood at {val} in {today.get('month')}, {float(pct or 0):.0%} of its last ten "
                      f"years (regime {today.get('regime')}). State it beside the forecast with what it does to the band "
                      "(coverage by regime) and whether any spike response is measured")
    return None


def check_league_backtest_stated(answer: str, history: Any) -> dict | None:
    """When the season model was scored on past seasons, the answer quotes how far its final table was out.

    Motivation (Mission 10, M10-3): a final-table forecast needs its measured error beside it. Logic: with a successful
    league_backtest, the answer must state one final-points MAE of the rating model with earlier seasons and prices
    (history_market) at some cut. None without one."""
    if not answer:
        return None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "league_backtest")
        if not isinstance(r, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else {}
        rows = [s for s in (full.get("summary") or []) if isinstance(s, dict) and s.get("model") == "history_market"]
        maes = [float(s["mae"]) for s in rows if isinstance(s.get("mae"), (int, float))]
        if not maes:
            lines = [x for x in (r.get("summary") or []) if isinstance(x, str) and "history_market" in x]
            maes = [float(m.group(1)) for x in lines if (m := re.search(r"MAE ([0-9.]+)", x))]
        if not maes:
            return None
        if any(_stated(answer, v) for v in maes):
            return _check("league_backtest_stated", True, "the answer quotes the season model's final-points error on past "
                                                          "seasons")
        return _check("league_backtest_stated", False,
                      "the season model was scored on past seasons (final-points MAE "
                      + ", ".join(f"{v:.2f}" for v in maes) + " at the cuts scored) and the answer does not say how far its "
                      "final table is usually out. Quote the MAE at the cut nearest this season's matchday and the paired "
                      "wins against last season's points and goals only")
    return None


_UNIT_WORDS = frozenset("""mt kg bbl troy oz ton tonne tonnes usd dollars dollar per cents sheet cubic meter metre dmtu mmbtu
index average avg spot price prices value values rate the and for of in obs obsvalue data series observation observations""".split())  # obs/data: SDMX 'OBS_VALUE', round 20261130-204224
MIN_TABLE_COLUMNS = 5      # a file with this many numeric columns is a multi-asset table, where a column can be misread
MATCH_POINTS = 12


def _series_tail(run_id: str, rel: str) -> list[float] | None:
    from prophet_agent.tools import series_io
    try:
        doc = json.loads((series_io.SANDBOX_ROOT / run_id / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ser = doc.get("series") if isinstance(doc, dict) else None
    vals = next(iter(ser.values()), None) if isinstance(ser, dict) else ser
    if not isinstance(vals, list):
        return None
    out = [float(v) for v in vals if isinstance(v, (int, float)) and v == v]
    return out[-MATCH_POINTS:] if len(out) >= MATCH_POINTS else None


def _input_tables(run_id: str) -> list[Path]:
    """CSV files in the in/ folders of the run and of the runs its carried files came from (a few runs back)."""
    from prophet_agent.tools import series_io
    root = series_io.SANDBOX_ROOT
    queue, seen, files = [run_id], set(), []
    while queue and len(seen) < 12:
        rid = queue.pop(0)
        if rid in seen or not re.fullmatch(r"[0-9a-f]{32}", rid or ""):
            continue
        seen.add(rid)
        inbox = root / rid / "in"
        if inbox.is_dir():
            files += [f for f in inbox.iterdir() if f.is_file() and f.suffix.lower() == ".csv"
                      and f.stat().st_size < 30_000_000]
        try:
            origin = json.loads((root / rid / "carried_from.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            origin = {}
        if isinstance(origin, dict):
            queue.extend(str(v) for v in origin.values())
    return files


def check_series_column(history: Any, goal: str = "") -> dict | None:
    """The series forecast is the column of the downloaded table that the goal asks for, by the column's name.

    Motivation: twice the gold forecast was another column of the World Bank Pink Sheet chosen by position: a fertiliser
    in $/mt (round 20261128-125459) and nickel at $15,436/mt (round 20261128-222642, the cell printed "Gold column name:
    Nickel ($/mt)" and relabelled it). The price-anchor check needs three dated quotes from research, which that round did
    not have. Logic: the newest forecast_report's source file gives the series' last 12 values; the CSV files the saving
    run and its carried inputs read are searched for the column with those values; in a table of at least five numeric
    columns, when the column's name has words and none of them is in the goal, the check fails and names the column."""
    import numpy as np
    try:
        import pandas as pd
    except ImportError:
        return None
    src = None
    for h in reversed(_flatten(history)):
        if isinstance(_ok_result(h, "forecast_report"), dict) and isinstance((h.get("args") or {}).get("source"), dict):
            src = h["args"]["source"]
            break
    if not src or not isinstance(src.get("run_id"), str):
        return None
    tail = _series_tail(src["run_id"], str(src.get("file") or "out/series.json"))
    if not tail:
        return None
    target = np.asarray(tail)
    low_goal = (goal or "").lower()
    for f in _input_tables(src["run_id"]):
        try:
            df = pd.read_csv(f)
        except Exception:                     # noqa: BLE001 - an unreadable file is not evidence either way
            continue
        num = {c: pd.to_numeric(df[c], errors="coerce").dropna().to_numpy() for c in df.columns}
        num = {c: v for c, v in num.items() if len(v) >= MATCH_POINTS}
        if len(num) < MIN_TABLE_COLUMNS:
            continue
        for col, v in num.items():
            if not np.allclose(v[-MATCH_POINTS:], target, rtol=1e-6, atol=1e-9):
                continue
            words = [w for w in re.findall(r"[a-z]{3,}", str(col).lower()) if w not in _UNIT_WORDS]
            if not words or any(w in low_goal for w in words):
                return _check("series_column_matches_goal", True, f"the series is the column '{col}' of {f.name}")
            return _check("series_column_matches_goal", False,
                          f"the series forecast is the column '{col}' of {f.name} (its last values match exactly), which the "
                          "goal does not ask for. Select the column by its name and unit, not its position, save the series "
                          "again and forecast it")
    return None


def check_error(fn: Any, exc: BaseException) -> dict:
    """A check that raised, as a finding of its own (severity warn): the check's name, the exception class and its message.

    The architecture review of 2026-12-12: a check that crashed returned "no finding", so a broken check passed every answer
    and nothing recorded it. A crash is now a named warn finding the loop writes as a check.error event and the corpus check
    keeps in its verdict. It does not block: whether a given check's crash blocks a finish is a policy decided per check."""
    names = getattr(getattr(fn, "__code__", None), "co_names", ()) or ()
    name = next((n for n in reversed(names) if n.startswith("check_")), getattr(fn, "__name__", "check"))
    return {"name": "check_error", "ok": False, "severity": "warn", "check": name,
            "detail": f"{name} raised {type(exc).__name__}: {str(exc)[:200]}"}


def prediction_checks(history: Any, goal: str = "", answer: str = "") -> list[dict]:
    """The checks above that apply, in order. Never raises: a check that raises is reported as a check_error (warn)."""
    out: list[dict] = []
    calls = (lambda: check_prediction_chart(history), lambda: check_flat_centre(history),
             lambda: check_grain(goal, history), lambda: check_answer_band(answer, history),
             lambda: check_answer_ranges(answer, history),
             lambda: check_market_ranges(answer, history), lambda: check_current_rate(answer, history),
             lambda: check_signals_gathered(history, goal), lambda: check_league_signals(history),
             lambda: check_fundamentals(history, goal), lambda: check_newest_level(history, goal),
             lambda: check_band_width(history, goal), lambda: check_market_band(history, goal),
             lambda: check_league_claims(answer, history), lambda: check_league_chances_stated(answer, history),
             lambda: check_market_stated(answer, history),
             lambda: check_table_cells(answer, history), lambda: check_data_fresh(answer, history),
             lambda: check_market_probability(history), lambda: check_model_probability(history),
             lambda: check_scenario_label_consistent(history),
             lambda: check_scenario_sign_consistent(history),
             lambda: check_citation_spans(history), lambda: check_row_values(history),
             lambda: check_price_anchor(history, goal),
             lambda: check_combination_stated(answer, history), lambda: check_league_backtest_stated(answer, history),
             lambda: check_calibration_stated(answer, history), lambda: check_scenarios_traced(answer, history),
             lambda: check_risk_stated(answer, history), lambda: check_combination_claims(answer, history),
             lambda: driver_quality.check_driver_test_claims(answer, history),
             lambda: driver_quality.check_risk_readings(answer, history),
             lambda: driver_quality.check_release_figures(answer, history),
             lambda: driver_quality.check_scenario_depth(history),
             lambda: driver_quality.check_transmission(history, goal),
             lambda: check_members_stated(answer, history), lambda: check_newest_series(history),
             lambda: check_series_column(history, goal), lambda: check_forecast_table(answer, history))
    for fn in calls:
        try:
            c = fn()
        except Exception as exc:               # noqa: BLE001 - a quality gate must not break a finish; the crash is reported
            c = check_error(fn, exc)
        if c is not None:
            out.append(c)
    return out


MEMBERS_SPREAD_SHARE = 0.5   # members whose end values spread over this share of the band's width must be stated


def _fmt_level(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.2f}"


def members_spread(history: Any) -> dict | None:
    """The combination's members at the last step against the delivered centre and band, from the newest forecast_report."""
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if not isinstance(r, dict):
            continue
        comb = r.get("combination") if isinstance(r.get("combination"), dict) else {}
        full = h.get("full") if isinstance(h.get("full"), dict) else r
        fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
        members = comb.get("members_final_median")
        if not isinstance(members, dict):
            centre = fc.get("centre") if isinstance(fc.get("centre"), dict) else {}
            members = centre.get("members_final")
        if not isinstance(members, dict):
            return None
        ends = {str(k): float(v[-1]) for k, v in members.items()
                if isinstance(v, list) and v and isinstance(v[-1], (int, float)) and math.isfinite(v[-1])}
        q = fc.get("quantiles") if isinstance(fc.get("quantiles"), dict) else {}
        lo, hi = q.get("0.1"), q.get("0.9")
        mid = q.get("0.5") or fc.get("point")
        if len(ends) < 3 or not (isinstance(lo, list) and lo and isinstance(hi, list) and hi and isinstance(mid, list) and mid):
            return None
        dates = fc.get("future_dates") or []
        weights = comb.get("weights") if isinstance(comb.get("weights"), dict) else {}
        return {"ends": ends, "weights": {str(k): float(v) for k, v in weights.items() if isinstance(v, (int, float))},
                "centre": float(mid[-1]), "lo": float(lo[-1]), "hi": float(hi[-1]),
                "spread": max(ends.values()) - min(ends.values()), "width": float(hi[-1]) - float(lo[-1]),
                "end_date": str(dates[-1])[:10] if dates else None}
    return None


def check_members_stated(answer: str, history: Any) -> dict | None:
    """When the combination's members end far apart, the answer says where the lowest and the highest end.

    Motivation (round 20261129-232627, AURATE): at 60 months the members ended at 2.55 % (the reaction function on inflation
    and unemployment gaps), 5.28 (mean reversion), 5.56 (TimesFM), 7.06 (the market path) and 9.56 (drift); the weights were
    near equal and the delivered centre, 5.48 %, read as one view. Where the fundamentals model and the trend rules
    disagree is the forecast's main uncertainty, and the reader must see it. Logic: with members whose end values spread
    over MEMBERS_SPREAD_SHARE of the delivered 10-90 width, the answer names the lowest and the highest member and states
    their end values. None otherwise."""
    if not answer:
        return None
    ms = members_spread(history)
    if not ms or ms["width"] <= 0 or ms["spread"] < MEMBERS_SPREAD_SHARE * ms["width"]:
        return None
    low = min(ms["ends"].items(), key=lambda kv: kv[1])
    high = max(ms["ends"].items(), key=lambda kv: kv[1])
    missing = [f"{k} {_fmt_level(v)}" for k, v in (low, high)
               if not (_alias(k).search(answer) or (k.startswith("timesfm") and "timesfm" in answer.lower()))
               or not _stated(answer, v)]
    if not missing:
        return _check("members_stated", True, f"the answer gives the lowest ({low[0]}) and highest ({high[0]}) member ends")
    return _check("members_stated", False,
                  f"the combination's members end far apart, {ms['spread'] / ms['width']:.0%} of the band's width; the answer does "
                  f"not give {', '.join(missing)}. Say where each forecaster ends and which of them rests on fundamentals. "
                  # Round 20261204-140733 (GOLD): the message gave the spread, "1,571 apart", a difference no call returned; the
                  # answer copied it, wrote four more member ends from memory (4,520 for positioning_model, whose path ended at
                  # 3,860) and ended partial on two unverified figures. The ends are stored: give each, and no derived figure.
                  "The stored ends, copy them as printed: "
                  + ", ".join(f"{k} {_fmt_level(v)}" for k, v in sorted(ms["ends"].items(), key=lambda kv: kv[1])))


def _newest_combination(history: Any) -> dict | None:
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if isinstance(r, dict):
            comb = r.get("combination")
            return comb if isinstance(comb, dict) else None
    return None


def stated_sentences(history: Any, names: set[str]) -> list[str]:
    """Sentences that state stored results the answer left out, for the "stated" checks named: the combination's weights,
    the band's record on the backtest, and today's risk reading.

    Motivation (round 20261129-203444): SPX ended partial on calibration_stated and AUUNEMP was held on combination_stated
    and risk_stated. Each check already held the figures the answer needed; the planner was sent back to make tool calls for
    a sentence. Logic: each sentence is written from the same stored result its check reads, at a precision the check
    accepts (weights and shares as percentages to one decimal)."""
    out: list[str] = []
    comb = _newest_combination(history)
    if "combination_stated" in names and comb and isinstance(comb.get("weights"), dict) and comb["weights"]:
        top = sorted(((k, float(v)) for k, v in comb["weights"].items() if isinstance(v, (int, float))), key=lambda kv: -kv[1])
        out.append("The centre line is the backtest-weighted combination of " + str(len(top)) + " forecasters; the largest "
                   "weights are " + ", ".join(f"{k} {100 * v:.1f}%" for k, v in top[:4]) + ".")
    band = comb.get("band") if comb else None
    cal = band.get("calibration") if isinstance(band, dict) else None
    if "calibration_stated" in names and isinstance(cal, dict) and cal.get("points"):
        cov = band.get("coverage_scored")
        parts = []
        if isinstance(cov, (int, float)):
            parts.append(f"held {100 * float(cov):.1f}% of outcomes")
        tails = [f"{100 * float(cal[k]):.1f}% {w}" for k, w in (("below_p10", "fell below the 10th percentile"),
                                                                  ("above_p90", "above the 90th"))
                 if isinstance(cal.get(k), (int, float))]
        sentence = "On the backtest the combination's 10-90% band " + (parts[0] if parts else "was scored")
        if tails:
            sentence += " (" + ", ".join(tails) + (f"; {cal['reading']}" if cal.get("reading") else "") + ")"
        sentence += "."
        if band.get("widened"):
            sentence += " The band was widened tail by tail to correct that record."
        out.append(sentence)
    if "scenarios_traced" in names:
        # Round 20261130-111357 (AUUNEMP): held on "3 scenario probabilities are judgement; say so", a fact of the stored
        # scenario arguments.
        sc = next((h for h in reversed(_flatten(history)) if isinstance(_ok_result(h, "scenario_forecast"), dict)), None)
        scen = [x for x in ((sc or {}).get("args") or {}).get("scenarios") or [] if isinstance(x, dict)]
        judged = [x for x in scen if str(x.get("probability_source") or "judgement").strip().lower() not in ("market", "model")]
        modelled = [x for x in scen if str(x.get("probability_source") or "").strip().lower() == "model"]
        if modelled:
            out.append("The recession scenario's probability is a model output (probit on the Chicago Fed financial conditions "
                       "index, scored against the base rate on 1995 to now): "
                       + ", ".join(f"{str(x.get('name'))[:60]} {100 * float(x['probability']):.0f}%" for x in modelled
                                   if isinstance(x.get("probability"), (int, float))) + ".")
        if judged:
            out.append("The scenario probabilities are judgement, not market prices: "
                       + ", ".join(f"{str(x.get('name'))[:60]} {100 * float(x['probability']):.0f}%" for x in judged
                                   if isinstance(x.get("probability"), (int, float))) + ".")
    if "league_backtest_stated" in names:
        # Round 20261201-190738 (EPL): held on "state the final-points MAE at the cut nearest this season's matchday and the
        # paired wins", all in the stored backtest; the composer left them out through six rewrites.
        for h in reversed(_flatten(history)):
            r = _ok_result(h, "league_backtest")
            if not isinstance(r, dict):
                continue
            full = h.get("full") if isinstance(h.get("full"), dict) else {}
            rows = [x for x in (full.get("summary") or []) if isinstance(x, dict) and x.get("model") == "history_market"
                    and isinstance(x.get("mae"), (int, float)) and isinstance(x.get("cut"), int)]
            if not rows:
                break
            row = max(rows, key=lambda x: x["cut"])
            paired = {x.get("against"): x for x in (full.get("paired") or []) if isinstance(x, dict) and x.get("cut") == row["cut"]}
            wins = [f"{label} in {paired[k]['wins']} of {paired[k]['seasons']} seasons"
                    for k, label in (("last_season", "last season's points"), ("goals_only", "the goals-only rating"))
                    if k in paired and isinstance(paired[k].get("wins"), int) and isinstance(paired[k].get("seasons"), int)]
            out.append(f"Measured on past seasons, the rating model with earlier seasons and closing prices missed final points "
                       f"by {row['mae']:.2f} on average after matchday {row['cut']}"
                       + ("; it beat " + " and ".join(wins) if wins else "") + ".")
            break
    if "members_stated" in names and (ms := members_spread(history)):
        order = sorted(ms["ends"].items(), key=lambda kv: kv[1])
        when = f" by {ms['end_date']}" if ms["end_date"] else " at the last step"
        out.append(f"Where the forecasters disagree{when}: "
                   + ", ".join(f"{k} ends at {_fmt_level(v)}" + (f" (weight {100 * ms['weights'][k]:.1f}%)"
                                                                 if k in ms["weights"] else "") for k, v in order)
                   + f"; the combined centre is {_fmt_level(ms['centre'])} with a 10-90% range of {_fmt_level(ms['lo'])} "
                   f"to {_fmt_level(ms['hi'])}. "
                   # Round 20261130-153905 (AURATE, GOLD): "Their spread, 7.01, is 119% of the band's width" put two derived
                   # figures in the answer that no call returned, and the answer was held as unverified. The sentence now
                   # compares the two without new numbers.
                   + ("Their disagreement is wider than the band." if ms["spread"] > ms["width"]
                      else "Their disagreement fits inside the band."))
    if "risk_stated" in names:
        for h in reversed(_flatten(history)):
            r = _ok_result(h, "risk_regime")
            if not isinstance(r, dict):
                continue
            today = r.get("today") if isinstance(r.get("today"), dict) else None
            if today and isinstance(today.get("percentile_10y"), (int, float)):
                out.append(f"Risk regime: {today.get('label')} stood at {today.get('value')} in {today.get('month')}, "
                           f"{100 * float(today['percentile_10y']):.0f}% of its last ten years (regime {today.get('regime')}).")
            break
    return out


def add_stated_sentences(answer: str, history: Any, names: set[str]) -> str:
    """The answer with stated_sentences inserted before its Outside context section (or at the end)."""
    lines = stated_sentences(history, names)
    if not lines:
        return answer
    block = "\n".join(f"- {s}" for s in lines)
    m = re.search(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?[ \t]*outside context", answer or "", re.I | re.M)
    if m:
        return answer[:m.start()].rstrip() + "\n\n" + block + "\n\n" + answer[m.start():]
    return (answer or "").rstrip() + "\n\n" + block


def pack_facts(history: Any, goal: str = "") -> str:
    """The delivered forecast's stored facts in a few lines: the last observation, the first and last step of the delivered
    range, the combination's weights and candidate scores, and the band's record on the backtest. Empty without a pack.

    Motivation (round 20261129-203444, GOLD): after compaction folded the forecast_report away, the evaluator said four times
    that the pack held no combination weights (it did: real_yield_dollar_model 0.22, drift 0.20 ...), and the gap answer gave
    the latest price as $2,758 when the series ended at $4,105. These facts are pinned beside the evidence so neither can be
    lost to compaction."""
    lines: list[str] = []
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if not isinstance(r, dict) or r.get("n_series"):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else r
        fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
        last = fc.get("last_observed") if isinstance(fc.get("last_observed"), dict) else None
        if last and last.get("value") is not None:
            lines.append(f"last observation: {str(last.get('date'))[:10]} = {last.get('value')}")
        comb = r.get("combination") if isinstance(r.get("combination"), dict) else {}
        w = comb.get("weights") if isinstance(comb.get("weights"), dict) else {}
        if w:
            lines.append("combination weights: " + ", ".join(f"{k} {float(v):.4f}" for k, v in
                                                            sorted(w.items(), key=lambda kv: -float(kv[1]))))
        if isinstance(comb.get("scores"), list) and comb["scores"]:
            lines.append("candidate scores on the backtest: " + "; ".join(str(x) for x in comb["scores"][:10]))
        band = comb.get("band") if isinstance(comb.get("band"), dict) else {}
        cal = band.get("calibration") if isinstance(band.get("calibration"), dict) else {}
        if cal:
            cov = band.get("coverage_scored")
            lines.append("band record on the backtest: "
                         + (f"10-90 coverage {100 * float(cov):.1f}%, " if isinstance(cov, (int, float)) else "")
                         + f"{100 * float(cal.get('below_p10', 0)):.1f}% below the 10th percentile, "
                         f"{100 * float(cal.get('above_p90', 0)):.1f}% above the 90th"
                         + (", widened" if band.get("widened") else ""))
        health = fc.get("health") if isinstance(fc.get("health"), dict) else {}
        if health.get("verdict"):
            lines.append(f"forecast health verdict: {health['verdict']}")
        break
    rows = delivered_rows(history)
    if rows:
        a, b = rows[0], rows[-1]
        lines.append(f"delivered range: first step {a['date']} centre {a['point']:.4g}, 10-90 {a['q10']:.4g} to {a['q90']:.4g}; "
                     f"last step {b['date']} centre {b['point']:.4g}, 10-90 {b['q10']:.4g} to {b['q90']:.4g}")
        if (line := outlook_comparison(history, rows, goal)):
            lines.append(line)
        from prophet_agent.runtime import monthly_path
        if monthly_path.derived_markdown(history, goal):
            lines.append("monthly values: the forecast is quarterly (the published grain); a monthly table derived from it "
                         "(each quarter's median and 10-90 range held for its three months) is appended to the answer by code")
    lines += league_facts(history)
    return "\n".join(f"- {x}" for x in lines)


def league_facts(history: Any) -> list[str]:
    """The newest season simulation's stored facts: its run and files, and the four leading teams' expected points, range
    and probabilities.

    Round 20261130-111357 (EPL): the evaluator said the simulation's files (league_forecast.csv, .png, .json) were "not
    present in the evidence" and the contenders' figures could not be verified; the simulate_season result listed six files
    under its run, but compaction had folded that step away."""
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "simulate_season")
        if not isinstance(r, dict):
            continue
        full = h.get("full") if isinstance(h.get("full"), dict) else r
        out = []
        files = full.get("files") or r.get("files")
        if isinstance(files, list) and files:
            out.append(f"season simulation run {full.get('run_id') or r.get('run_id')}: files "
                       + ", ".join(str(f.get("path") if isinstance(f, dict) else f) for f in files[:8]))
        teams = [t for t in full.get("teams") or [] if isinstance(t, dict) and t.get("team")]
        teams.sort(key=lambda t: -float(t.get("expected_final") or 0))
        for t in teams[:4]:
            fin = t.get("final") if isinstance(t.get("final"), dict) else {}
            probs = ", ".join(f"{k} {100 * float(t[k]):.1f}%" for k in ("title", "top_places", "relegation")
                              if isinstance(t.get(k), (int, float)))
            out.append(f"simulated {t['team']}: expected final {float(t.get('expected_final') or 0):.1f} points"
                       + (f" (10-90 {fin.get('p10')} to {fin.get('p90')})" if fin else "") + (f"; {probs}" if probs else ""))
        return out
    return []


def outlook_comparison(history: Any, rows: list[dict], goal: str = "") -> str | None:
    """The IMF's projected unemployment rate beside the forecast's calendar-year means, for the years the forecast covers in
    full (twelve months or four quarters). Only for an unemployment goal; None otherwise or without both results."""
    from prophet_agent.research import driver_families as dfam
    if dfam.detect(goal or "") != "labour_market":
        return None
    res = next((r for h in reversed(_flatten(history)) if isinstance((r := _ok_result(h, "official_outlook")), dict)), None)
    lur = next((x for x in (res or {}).get("indicators") or [] if isinstance(x, dict) and x.get("indicator") == "LUR"), None)
    if not lur:
        return None
    years: dict[int, list[float]] = {}
    for r in rows:
        if re.match(r"\d{4}-", str(r.get("date") or "")):
            years.setdefault(int(str(r["date"])[:4]), []).append(float(r["point"]))
    per_year = max((len(v) for v in years.values()), default=0)
    if per_year not in (4, 12):
        return None
    imf = {int(p["year"]): p["value"] for p in lur.get("projection") or []}
    pairs = [(y, imf[y], sum(v) / len(v)) for y, v in sorted(years.items()) if len(v) == per_year and y in imf]
    if not pairs:
        return None
    return (f"official projection ({res.get('vintage') or 'IMF WEO'}, unemployment rate, annual average) beside the "
            "forecast's calendar-year mean: " + "; ".join(f"{y} IMF {i:g} vs forecast {f:.2f}" for y, i, f in pairs))


_TARGET_IN_FORCE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*per cent, in force since (\d{4}-\d{2}-\d{2})")
_RATE_WORDS = re.compile(r"\b(?:cash rate|policy rate|official (?:interest )?rate|interest rate|rate target|target rate|"
                         r"target|current rate)\b", re.I)
_MARKET_WORDS = re.compile(r"\b(?:implied|pricing|priced|market|futures|bills?|swaps?|OIS|yields?|curve)\b", re.I)
_NOW_WORDS = re.compile(r"\b(?:current(?:ly)?|now|is|stands?|stood|as (?:of|at)|in force|today|latest)\b", re.I)
_AHEAD = re.compile(r"\b(?:forecast|centre|center|expect\w*|range|by (?:19|20)\d\d|over the next|scenario|probabilit\w*|"
                    r"would|could|path|median|percentile|band|average\w*|mean|peak\w*|low\w*|high\w*|cut|hike|rise|fall|"
                    r"decline|by end|end of|horizon|history|since (?:19|20)\d\d|in (?:19|20)\d\d|20\d\d[-–]\d)\b", re.I)
_PCT = re.compile(r"(?<![\d.])(\d{1,2}(?:\.\d{1,3})?)\s*(?:%|per ?cent)")


def target_in_force(history: Any) -> tuple[float, str] | None:
    """(value, since) of the policy rate target in force, from a download that carries it (opendata rba_months_from_daily)."""
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "download_open_data")
        if isinstance(r, dict) and isinstance(r.get("target_in_force"), str):
            m = _TARGET_IN_FORCE.match(r["target_in_force"])
            if m:
                return float(m.group(1)), m.group(2)
    return None


def _current_rate_findings(answer: str, history: Any) -> list[tuple[str, str]]:
    """(sentence, figure) for each sentence that states the current policy rate at a figure other than the target in force
    or the newest month's mean."""
    tif = target_in_force(history)
    if tif is None or not answer:
        return []
    allowed = [tif[0]]
    last = None
    for h in reversed(_flatten(history)):
        r = _ok_result(h, "forecast_report")
        if isinstance(r, dict):
            full = h.get("full") if isinstance(h.get("full"), dict) else r
            fc = full.get("forecast") if isinstance(full.get("forecast"), dict) else {}
            last = (fc.get("last_observed") or {}).get("value") if isinstance(fc.get("last_observed"), dict) else None
            break
    if isinstance(last, (int, float)):
        allowed.append(float(last))
    out = []
    for sent in re.split(r"(?<=[.;!?])\s+|\n+", answer):
        names_target = bool(_TARGET_WORD.search(sent)) and not _MEAN_WORDS.search(sent)
        dated_now = names_target and any(d >= tif[1] for d in _days_in(sent))
        if not (_RATE_WORDS.search(sent) and (_NOW_WORDS.search(sent) or dated_now)) or _AHEAD.search(sent) \
                or _MARKET_WORDS.search(sent):
            continue
        figs = [m.group(1) for m in _PCT.finditer(sent)]
        # Round 20261130-101126 (AURATE): "The RBA cash rate target was 4.83% on 30 November 2026" gave November's mean
        # of the daily target as the target; the target on that day was 4.85. A sentence that calls the figure the target,
        # and not an average, must give the target.
        ok = [tif[0]] if names_target else allowed
        if not figs or any(abs(float(f) - a) <= 0.0051 for f in figs for a in ok):
            continue
        out.append((sent, figs[0]))
    return out


_TARGET_WORD = re.compile(r"\btarget\b", re.I)
_MEAN_WORDS = re.compile(r"\b(?:average\w*|mean|monthly)\b", re.I)
_MONTH_NUMBER = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"), start=1)}
_DAY_TEXT = re.compile(r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|"
                       r"December)\s+(\d{4})\b|\b(\d{4}-\d{2}-\d{2})\b", re.I)


def _days_in(sentence: str) -> list[str]:
    """ISO days a sentence names ("30 November 2026", "2026-11-30")."""
    out = []
    for m in _DAY_TEXT.finditer(sentence):
        if m.group(4):
            out.append(m.group(4))
        else:
            out.append(f"{m.group(3)}-{_MONTH_NUMBER[m.group(2).lower()]:02d}-{int(m.group(1)):02d}")
    return out


def check_current_rate(answer: str, history: Any) -> dict | None:
    """A sentence that gives the policy rate in force now gives the target in force (or the newest month's mean).

    Motivation (round 20261129-203444, AURATE): the answer said "The RBA cash rate target is 4.35% as of the 3 November 2026
    meeting" and "Current rate: 4.35% (RBA media release 3 Nov 2026)"; the download carried the target in force, 4.85 per cent
    since 2026-11-04. 4.35 was the target from November 2023, read from an old page. Logic: with a download that carries the
    target in force, each sentence naming the rate with a word of the present (is, current, as of, in force) and no word of
    the forecast or the past must state that target or the newest month's mean. None without that download or an answer."""
    tif = target_in_force(history)
    if tif is None or not answer:
        return None
    wrong = _current_rate_findings(answer, history)
    if not wrong:
        return _check("answer_current_rate", True, f"the answer gives the target in force ({tif[0]:g} per cent)")
    shown = "; ".join(f"'{s.strip()[:120]}' ({f}%)" for s, f in wrong[:3])
    return _check("answer_current_rate", False,
                  f"these sentences give the rate in force as a figure other than the target in force, {tif[0]:g} per cent "
                  f"since {tif[1]} (from the official daily series): {shown}. State the target in force; a page that gives "
                  "another figure is older than the data")


def fix_current_rate(answer: str, history: Any) -> str:
    """The answer with each wrong current-rate figure replaced by the target in force, written to the same decimals."""
    tif = target_in_force(history)
    if tif is None:
        return answer
    for sent, fig in _current_rate_findings(answer, history):
        decimals = len(fig.split(".")[1]) if "." in fig else 2
        new_sent = re.sub(r"(?<![\d.])" + re.escape(fig) + r"(?=\s*(?:%|per ?cent))", f"{tif[0]:.{max(decimals, 2)}f}", sent)
        answer = answer.replace(sent, new_sent, 1)
    return answer
