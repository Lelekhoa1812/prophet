"""Scenario-weighted forecasts: political, geopolitical and policy scenarios applied to a delivered forecast distribution.

Motivation vs Logic
Motivation (owner review, 2026-11-27): the forecasts left out the political, geopolitical and economic events that drive the
outcome. A statistical model of a series' history cannot know that a central bank has signalled a hike, that a tariff starts
in March, or that an election may bring a stimulus. An analyst states such events as scenarios with a probability and an
impact and mixes them into the forecast, so the delivered range carries them.
Logic: the base distribution at each step is the delivered pack's quantiles (10, 30, 50, 70, 90; tails extended as a normal
from the outer quantiles). Each simulated path draws one uniform rank used at every step (so a path stays high or low through
the horizon, as the pack's own paths do), and one scenario by its probability (the rest of the mass is the base case). A
scenario adds a shift from its start step, reached over ``ramp`` steps and held (or faded out after ``end``); the shift is
in the series' units, or a percentage of the base median, and is itself uncertain (``shift_sd`` as a share of the shift).
``band_scale`` widens or narrows the spread around the median inside that scenario. The output is the mixture's quantiles,
each scenario's own median path, and the probability-weighted shift at the last step.
Gate (owner decision, 2026-12-07, "gate the centre"): a shift moves the centre only when the scenario names a driver that
``driver_scan`` adopted out of sample in the same mission (``held_by_gate``). A held shift adds a zero-mean spread of its size.
"""
from __future__ import annotations

import re
from typing import Any

import numpy as np
from scipy.special import ndtri

KNOTS = (0.1, 0.3, 0.5, 0.7, 0.9)
OUT_LEVELS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
Z90 = float(ndtri(0.9))


def _base_draws(q: dict[float, np.ndarray], u: np.ndarray) -> np.ndarray:
    """Values at rank u (n,) for each step from the quantile knots q {level: (h,)} -> (n, h). Linear between knots; beyond
    the outer knots, a normal tail with the outer half-width read as 1.28 standard deviations."""
    levels = np.array(sorted(q))
    vals = np.vstack([q[k] for k in levels])                     # (k, h)
    n, h = u.size, vals.shape[1]
    out = np.empty((n, h))
    lo_sd = np.maximum((vals[levels.searchsorted(0.5)] - vals[0]) / Z90, 1e-12)
    hi_sd = np.maximum((vals[-1] - vals[levels.searchsorted(0.5)]) / Z90, 1e-12)
    inner = (u >= levels[0]) & (u <= levels[-1])
    for j in range(h):
        out[inner, j] = np.interp(u[inner], levels, vals[:, j])
    z = ndtri(np.clip(u, 1e-6, 1 - 1e-6))
    lo, hi = u < levels[0], u > levels[-1]
    out[lo] = vals[0][None, :] + (z[lo, None] - ndtri(levels[0])) * lo_sd[None, :]
    out[hi] = vals[-1][None, :] + (z[hi, None] - ndtri(levels[-1])) * hi_sd[None, :]
    return out


def _profile(h: int, start: int, ramp: int, end: int | None) -> np.ndarray:
    """Share of the full shift at each of h steps (1-based start): 0 before start, rising over ramp steps, held, and faded
    over ramp steps after end."""
    k = np.arange(1, h + 1, dtype=float)
    up = np.clip((k - start + 1) / max(ramp, 1), 0.0, 1.0)
    if end is not None:
        down = np.clip(1.0 - (k - end) / max(ramp, 1), 0.0, 1.0)
        up = np.minimum(up, down)
    return up


_PLAIN_NUMBER = re.compile(r"^\s*([+\-\u2212]?\d+(?:\.\d+)?)\s*%?\s*$")


def _plain_number(v: Any) -> Any:
    """A shift written as text ("+8", "-6", "-8%", "0.25") read as the number it states; anything else is returned as given.

    Round 20261202-133559 (GOLD): the next-call hint carried a text placeholder for the shift, the lead wrote "+8" and "-6",
    the call was refused ("the shift must be a number"), and the mission left without its scenarios. A signed figure
    in text is a number; a placeholder such as '<signed per cent>' still is not."""
    if isinstance(v, str):
        m = _PLAIN_NUMBER.match(v)
        if m:
            return float(m.group(1).replace("\u2212", "-"))
    return v


def _hold_path(s: dict, median: list[float] | None, h: int, name: str) -> dict:
    """A scenario given as hold_at (the value the series holds at, such as the current cash rate for a hold) becomes the
    shift path from the base median to that value. Round 20261129-232627 (AURATE): "RBA holds through 2027" was sent as a
    shift of 0, which is the base case, and refused three times; a hold against a centre that drifts is not a zero shift."""
    if s.get("hold_at") is None:
        return s
    v = s["hold_at"]
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not np.isfinite(v):
        raise ValueError(f"scenario {name!r}: hold_at must be the number the series holds at (for example 4.85)")
    if any(s.get(k) is not None for k in ("shift", "shift_pct", "shift_path")):
        raise ValueError(f"scenario {name!r}: give hold_at or a shift, not both")
    if not median or len(median) != h:
        raise ValueError(f"scenario {name!r}: hold_at needs the base forecast's centre line")
    return {**{k: x for k, x in s.items() if k != "hold_at"}, "shift_path": [float(v) - float(m) for m in median]}


def _step_of(value: Any, dates: list[str] | None, name: str, what: str, last: bool = False) -> Any:
    """A date in the forecast window as its step (1-based): the first step on or after it for a start, the last step on or
    before it for an end. Anything else is returned as given for the checks that follow."""
    if not isinstance(value, str):
        return value
    if not dates:
        raise ValueError(f"scenario {name!r}: {what} is a date but the forecast has no dates; give a step number")
    if last:
        hit = [j for j, d in enumerate(dates, start=1) if d[:len(value)] <= value]
        if not hit:
            raise ValueError(f"scenario {name!r}: {what} {value} is before the forecast window ({dates[0]} to {dates[-1]})")
        return hit[-1]
    hit = [j for j, d in enumerate(dates, start=1) if d[:len(value)] >= value]
    if not hit:
        raise ValueError(f"scenario {name!r}: {what} {value} is after the forecast window ({dates[0]} to {dates[-1]})")
    return hit[0]


MAX_SCENARIO_TOTAL = 0.95   # the share the scenarios may hold together; the rest is the base case

# Mission 20 (owner decision 2026-12-09, after the deep research "Judgement scenario weighting methods"): in live runs judgement
# scenarios held about 80% of the probability (SPX 4f531250, GOLD f0edf099) and the base case 8%. No central bank lets judgement
# hold most of the mass, and a cap on the total says nothing about how far the mass moves the forecast. With no scored record of
# judgement yet, its weight is a prior and is bounded on two quantities: its share (the base case keeps at least half; judgement
# at most a quarter in total and a tenth per scenario; market and model prices count toward the base floor only) and its distance
# from the base (the weighted Gaussian divergence of the judgement scenarios from the base, at most 0.05 nats, which bounds the
# mixture's own divergence by convexity). The numbers are design choices, not sourced facts; weight is earned later from the
# adjustment ledger's scores (overlay_record), through a credibility blend.
BASE_FLOOR = 0.50
JUDGEMENT_CAP = 0.25
JUDGEMENT_BRANCH_CAP = 0.10
DIVERGENCE_BUDGET = 0.05    # nats
TAIL_MOVE_SHARE = 0.25      # a 10th or 90th percentile moved by more than this share of the base 10-90 width needs a reason
_Z_WIDTH = 2.5631031310892007   # the 10-90 width of a standard normal


# Round 20261209-072935 (SPX 4f531250): the lead sent shift {"kind": "level", "value_pct": -0.25} for a US recession it described
# as "median drawdown ~25-30%", was refused four times with "the shift must be a number", then sent shift -0.25: a quarter of an
# index point on a level near 8,000. Every scenario of that mission moved the S&P 500 by less than 0.01%, while the answer said
# "-25% level shift if recession". A nested shift is answered with the flat fields it maps to, in the lead's own numbers, and a
# shift too small for the series, or a per-cent shift that disagrees with the per cent its own reason states, is refused.
MIN_LEVEL_SHARE = 0.002     # an absolute shift under 0.2% of the base level is no event's move
_PCT_IN_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent)", re.I)


def _nested_shift_message(name: str, raw: dict) -> str:
    v = next((raw[k] for k in ("value_pct", "pct", "percent", "value", "size") if isinstance(raw.get(k), (int, float))
              and not isinstance(raw.get(k), bool)), None)
    kind = str(raw.get("kind") or "").lower()
    hint = ""
    if v is not None and kind.startswith("vol"):
        hint = f" For a wider range write band_scale {1 + abs(v) if abs(v) <= 1 else 1 + abs(v) / 100:g} with a small shift_pct."
    elif v is not None and any(k in raw for k in ("value_pct", "pct", "percent")):
        pct = v * 100 if abs(v) <= 1 else v
        hint = f" For {pct:+g} per cent of the base median write shift_pct {pct:g}."
        if abs(v) <= 1 and v != 0:
            # The field's name says per cent, but a value of 1 or less is read as a fraction (the 2026-12-09 lead meant -0.25
            # as minus 25 per cent). Say so, and give the other reading, so a per-cent value is not silently multiplied.
            hint += f" That reads {v:+g} as a fraction; if you meant {v:+g} per cent, write shift_pct {v:g}."
    return (f"scenario {name!r}: shift is one number, not an object. Use the flat fields: shift_pct (per cent of the base "
            "median, -25 for minus 25 per cent), or shift (in the series' own units), with start, end, ramp and band_scale "
            "beside it." + hint)


_PROB_NEAR = re.compile(r"chance|probabilit|odds|likel|priced at|implied", re.I)


def _check_shift_scale(name: str, s: dict, val: float, absolute: bool, median: list[float] | None) -> None:
    text = f"{s.get('why') or ''} {s.get('reason') or ''} {name}"
    # A per cent that is a probability ("a 90% chance", "probability of 30%") is not the move (code review 2026-12-09).
    stated = [float(m.group(1)) for m in _PCT_IN_TEXT.finditer(text) if 1 <= float(m.group(1)) <= 100
              and not _PROB_NEAR.search(text[max(0, m.start() - 20):m.end() + 25])]
    if absolute and median:
        level = float(np.nanmean(np.abs(np.asarray(median, dtype=float))))
        if np.isfinite(level) and level > 0 and abs(val) < MIN_LEVEL_SHARE * level:
            pct = abs(val) * 100 if abs(val) <= 1 else None
            raise ValueError(
                f"scenario {name!r}: shift {val:g} is in the series' own units, {100 * abs(val) / level:.3g}% of the base "
                f"level ({level:,.4g}), too small to be the event's move"
                + (f"; if {val:g} meant {val * 100:+g} per cent, write shift_pct {val * 100:g}" if pct is not None else "")
                + ". Give shift_pct in per cent, or shift in the series' units")
    if not absolute and abs(val) < 1 and stated:
        meant = [x for x in stated if abs(x - 100 * abs(val)) <= max(1.0, 0.25 * x)]
        if meant:
            raise ValueError(f"scenario {name!r}: shift_pct is in per cent; {val:g} is {abs(val):g} of one per cent while "
                             f"the reason states {meant[0]:g}%. Write shift_pct {val * 100:g} for {val * 100:+g} per cent")

def validate(scenarios: Any, h: int, dates: list[str] | None, median: list[float] | None = None) -> list[dict]:
    """Checked scenarios: name, probability (each above 0, together at most 1), shift, shift_pct or hold_at, start and end
    (steps 1..h or dates in the forecast window), ramp, shift_sd, band_scale. Raises ValueError with the fix."""
    if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= 6:
        raise ValueError("scenarios must be a list of 1 to 6 objects {name, probability, shift or shift_pct, start, ...}")
    out = []
    for i, s in enumerate(scenarios):
        if not isinstance(s, dict):
            raise ValueError(f"scenario {i + 1} must be an object")
        name = str(s.get("name") or "").strip()[:60]
        if not name:
            raise ValueError(f"scenario {i + 1} needs a name (for example 'RBA hikes in February')")
        s = _hold_path(s, median, h, name)
        p = s.get("probability")
        if not isinstance(p, (int, float)) or isinstance(p, bool) or not 0 < p < 1:
            raise ValueError(f"scenario {name!r}: probability must be a number between 0 and 1 (0.25 for one in four)")
        has_abs, has_pct = s.get("shift") is not None, s.get("shift_pct") is not None
        path = s.get("shift_path")
        if (has_abs + has_pct + (path is not None)) != 1:
            # Round 20261210-194700 (GOLD 65f61dbd): every scenario gave impact_pct {low, high}; the lead had no call left to
            # find out what to send instead. Name what was given and is not read, and how a range becomes one figure.
            unread = sorted(k for k in s if re.search(r"impact|effect|move|change|pct|percent", str(k), re.I)
                            and k not in ("shift", "shift_pct", "shift_path", "path_of"))
            hint = (f" ({', '.join(unread)} is not read: give the move as shift_pct, one number; for a range such as "
                    "8 to 15, use one value, such as its middle, and give the range in why)") if unread else ""
            raise ValueError(f"scenario {name!r}: give exactly one of shift (in the series' units, for example 0.25 for "
                             "a quarter-point rate rise), shift_pct (per cent of the base median, for example -8) or "
                             "path_of (a candidate of the combination)" + hint)
        if path is not None:
            if (not isinstance(path, list) or len(path) != h
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v) for v in path)):
                raise ValueError(f"scenario {name!r}: shift_path must hold {h} numbers, one per step")
            val = 0.0
        else:
            raw = s.get("shift") if has_abs else s.get("shift_pct")
            if isinstance(raw, dict):
                raise ValueError(_nested_shift_message(name, raw))
            val = _plain_number(raw)
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not np.isfinite(val):
            raise ValueError(f"scenario {name!r}: the shift must be a number")
        if path is None and val != 0:
            _check_shift_scale(name, s, val, has_abs, median)
        # M10-6: a scenario moves the forecast, and the move comes from somewhere a reader can check.
        if path is None and val == 0:
            # Round 20261212-054142 (SPX 1be29e39): "Elevated policy uncertainty" came with shift_pct 0 and band_scale 1.3; the
            # refusal did not say a band alone is not a scenario, the lead re-sent the same call and the run ended stalled.
            band = s.get("band_scale")
            if isinstance(band, (int, float)) and not isinstance(band, bool) and band != 1:
                raise ValueError(f"scenario {name!r}: band_scale with a shift of 0 widens the band without moving the median, "
                                 "and a scenario must move the median. Leave this scenario out and send the others; say in "
                                 "the answer that this reading argues for a wider range, or give the shift the event "
                                 "implies, read from a tool output")
            raise ValueError(f"scenario {name!r}: a shift of 0 moves nothing; that is the base case. Give the shift the "
                             "event implies, read from a tool output, or hold_at (the value the series holds at, for "
                             "example the current rate for a hold)")
        if path is not None and max(abs(float(v)) for v in path) == 0:
            raise ValueError(f"scenario {name!r}: this path is the delivered median; it moves nothing")
        start = _step_of(s.get("start", 1), dates, name, "start")
        # Round 20261209-093233 (SPX 05ef2566): start 0 for "from now" was refused on every scenario and the lead re-sent all
        # four with start 1. Step 0 is the last observation; a shift from now starts at the first forecast step.
        if start == 0 and not isinstance(start, bool):
            start = 1
        if not isinstance(start, int) or isinstance(start, bool) or not 1 <= start <= h:
            raise ValueError(f"scenario {name!r}: start must be a step from 1 to {h} or a date in the window")
        ramp = s.get("ramp", 1)
        end = _step_of(s.get("end"), dates, name, "end", last=True)
        if not isinstance(ramp, int) or isinstance(ramp, bool) or not 1 <= ramp <= h:
            raise ValueError(f"scenario {name!r}: ramp must be a whole number of steps from 1 to {h}")
        # Round 20261202-201223 (VNUNEMP, 8 quarters): end 24 (months) after the horizon refused every scenario, the call was not
        # retried and the fundamentals check failed on "no scenario run". An end after the last step is the shift held to the end.
        if isinstance(end, int) and not isinstance(end, bool) and end > h:
            end = None
        if end is not None and (not isinstance(end, int) or isinstance(end, bool) or not start <= end <= h):
            raise ValueError(f"scenario {name!r}: end must be a step from start to {h}, or left out to hold the shift")
        sd = s.get("shift_sd", 0.3)
        scale = s.get("band_scale", 1.0)
        if not isinstance(sd, (int, float)) or isinstance(sd, bool) or not 0 <= sd <= 2:
            raise ValueError(f"scenario {name!r}: shift_sd is the impact's uncertainty as a share of the shift, 0 to 2")
        if not isinstance(scale, (int, float)) or isinstance(scale, bool) or not 0.5 <= scale <= 3:
            raise ValueError(f"scenario {name!r}: band_scale must be from 0.5 to 3")
        src = str(s.get("probability_source") or "judgement").strip().lower()
        if src not in ("market", "model", "judgement"):
            raise ValueError(f"scenario {name!r}: probability_source must be 'market' (read from market pricing, with its "
                             "URL as evidence), 'model' (read from a model with a record, such as recession_probability) "
                             "or 'judgement'")
        if src == "market" and len(str(s.get("evidence") or "").strip()) < 6:
            raise ValueError(f"scenario {name!r}: a market probability needs the URL of the pricing as evidence")
        if src == "model" and len(str(s.get("evidence") or "").strip()) < 6:
            raise ValueError(f"scenario {name!r}: a model probability needs the call that produced it as evidence "
                             "(for example 'recession_probability step 12')")
        if len(str(s.get("evidence") or "").strip()) < 6:
            raise ValueError(f"scenario {name!r}: evidence must name the tool output the shift is read from: a URL or "
                             "source id from web_research, a run id, a market price, or path_of a candidate")
        out.append({"name": name, "probability": float(p), "probability_source": src,
                    "kind": "path" if path is not None else ("level" if has_abs else "pct"), "shift": float(val),
                    **({"shift_path": [float(v) for v in path]} if path is not None else {}),
                    "start": int(start), "ramp": int(ramp), "end": end, "shift_sd": float(sd), "band_scale": float(scale),
                    "driver": str(s.get("driver") or "").strip()[:80],
                    "why": str(s.get("why") or "")[:300], "evidence": str(s.get("evidence") or "")[:300]})
    total = sum(s["probability"] for s in out)
    if total > 1 + 1e-9:
        raise ValueError(f"the scenario probabilities add to {total:.2f}; together they must be at most 1 (the rest is the "
                         "base case)")
    # Panel round 20261206-194609 (GOLD): two weights (11.7 % and 88.3 %) were scaled to sum to 1.0 after a third was dropped, so
    # "the base-case probability is therefore 0 %" reached the answer. Scenarios are departures from the base forecast, not a
    # partition of the outcomes: one that holds nearly all the weight is the base case, which the base forecast already carries.
    if total > MAX_SCENARIO_TOTAL + 1e-9:
        raise ValueError(f"the scenario probabilities add to {total:.2f}, which leaves no base case; they may hold at most "
                         f"{MAX_SCENARIO_TOTAL:.2f} together, and judgement scenarios are then fitted so the base case keeps at "
                         f"least {BASE_FLOOR:.2f}. " + _no_base_hint(out))
    names = [s["name"].lower() for s in out]
    if len(set(names)) != len(names):
        raise ValueError("each scenario needs its own name")
    return out


def _no_base_hint(out: list[dict]) -> str:
    """What to change when the scenarios leave no base case, naming the scenario at fault.

    Panel round 20261212-160928 (GOLD): Kalshi priced "Fed funds rate above 4.25% by Jan 27 2027" at 0.745; with the recession
    model's 0.114 and a 0.1 judgement branch the total was 0.96. The refusal said "drop it, or lower the weights"; the lead
    lowered the market probability to 0.25, the evaluator refused a market label that no longer matched the price, the lead put
    0.745 back, and the mission stalled between the two. A market or model probability must match its source, so the advice
    names the scenario that is the base case, or the room left for judgement."""
    big = max(out, key=lambda s: s["probability"])
    fixed = sum(s["probability"] for s in out if not _judged(s))
    if big["probability"] >= BASE_FLOOR:
        tail = ("" if _judged(big) else f"; it is a {big['probability_source']} probability and must match its source, so do "
                                        "not lower it")
        return (f"'{big['name']}' holds {big['probability']:.3f} by itself: the outcome expected is the base case the base "
                f"forecast already carries. Drop it from the scenarios and state it in the answer as support for the base "
                f"case{tail}")
    if fixed <= MAX_SCENARIO_TOTAL + 1e-9:
        return (f"the market and model scenarios hold {fixed:.3f}, which must match their sources; lower the judgement "
                f"probabilities to {max(0.0, MAX_SCENARIO_TOTAL - fixed):.3f} together at most, or drop one")
    return ("the market and model scenarios alone hold more than the cap and must match their sources: drop the one that "
            "describes the outcome expected, and keep the departures from it")


def _judged(s: dict) -> bool:
    return str(s.get("probability_source") or "judgement") == "judgement"


def _floor3(x: float) -> float:
    return float(np.floor(x * 1000 + 1e-9) / 1000)


def fitted_probabilities(scen: list[dict]) -> list[float] | None:
    """Each scenario's probability within the caps: judgement ones cut to the per-scenario cap, then scaled together to the
    judgement cap and to what the base floor leaves after the market and model prices. None when the priced scenarios alone
    leave the base case less than the floor (no judgement weight can fix that)."""
    priced = sum(s["probability"] for s in scen if not _judged(s))
    if priced > 1 - BASE_FLOOR + 1e-9:
        return None
    room = min(JUDGEMENT_CAP, 1 - BASE_FLOOR - priced)
    cut = [min(s["probability"], JUDGEMENT_BRANCH_CAP) if _judged(s) else s["probability"] for s in scen]
    held = sum(c for c, s in zip(cut, scen) if _judged(s))
    k = min(1.0, room / held) if held > 0 else 1.0
    return [_floor3(c * k) if _judged(s) and (k < 1 or c < s["probability"]) else c for c, s in zip(cut, scen)]


def within_caps(out: list[dict], fit: bool = False) -> list[dict]:
    """The validated scenarios with judgement inside its caps: a lead's call over them is refused with the probabilities that
    fit; a harness call (fit) has them lowered, each keeping its stated_probability."""
    fitted = fitted_probabilities(out)
    if fitted is None:
        priced = [s for s in out if not _judged(s)]
        big = max(priced, key=lambda s: s["probability"])
        head = (f"the market and model scenarios hold {sum(s['probability'] for s in priced):.2f} together, which leaves the "
                f"base case under {BASE_FLOOR:.0%}; the base case must stay the most likely outcome. ")
        if big["probability"] > BASE_FLOOR:
            raise ValueError(head + f"{big['name']!r} is priced at {big['probability']:.0%}, so it is what the base forecast "
                             "should carry: build it into the base (path_of a candidate that follows it) and give its opposite as "
                             f"the scenario, at {1 - big['probability']:.3g}")
        raise ValueError(head + "Keep the priced scenarios that bear most on the target and drop the others, so together they "
                         f"hold at most {1 - BASE_FLOOR:.2f}")
    if all(abs(f - s["probability"]) < 1e-9 for f, s in zip(fitted, out)):
        return out
    if not fit and any(f <= 0 for f, s in zip(fitted, out) if _judged(s)):
        # Audit 2026-12-09 (code review): priced scenarios at exactly the floor left no judgement room, and the refusal asked
        # for probabilities of 0, which validate() refuses.
        priced = sum(s["probability"] for s in out if not _judged(s))
        names = ", ".join(repr(s["name"]) for s in out if _judged(s))
        raise ValueError(f"the market and model scenarios hold {priced:.2f}, which leaves the base case at its floor of "
                         f"{BASE_FLOOR:.2f}, so there is no room for judgement scenarios: drop {names}, or keep fewer priced "
                         "scenarios (those that bear most on the target)")
    if not fit:
        raise ValueError(
            f"judgement probabilities are a prior with no scored record yet, so they are capped: at most "
            f"{JUDGEMENT_BRANCH_CAP:.2f} each and {JUDGEMENT_CAP:.2f} together, and the base case keeps at least "
            f"{BASE_FLOOR:.2f} after the market and model prices. Send the same scenarios with these probabilities: "
            + "; ".join(f"{s['name']} {f:g}" for f, s in zip(fitted, out))
            + ". Or price a scenario from a market or a model (probability_source 'market' or 'model', with its evidence)")
    for f, s in zip(fitted, out):
        if abs(f - s["probability"]) >= 1e-9:
            s["stated_probability"], s["probability"] = s["probability"], f
    return out


def divergence(quantiles: dict[float, list[float]], scenarios: list[dict], tested: set[str] | None = None,
               gate: bool = True) -> list[float]:
    """Each scenario's divergence from the base in nats: the Gaussian KL(scenario || base) at the step where it is largest. The
    base spread at a step is its 10-90 width over 2.563; a scenario adds its mean shift (none when the centre gate holds it),
    scales the spread by band_scale and adds the shift's own spread (shift_sd of it, or the whole shift when held)."""
    q = {float(k): np.asarray(v, float) for k, v in quantiles.items()}
    median = q[0.5]
    h = median.size
    sd0 = (q[0.9] - q[0.1]) / _Z_WIDTH if 0.9 in q and 0.1 in q else np.full(h, np.nan)
    out = []
    for s in scenarios:
        prof = _profile(h, s["start"], s["ramp"], s["end"])
        if s["kind"] == "path":
            full = np.asarray(s["shift_path"], dtype=float)
        else:
            full = np.full(h, s["shift"]) if s["kind"] == "level" else s["shift"] / 100.0 * median
        move = prof * full
        held = held_by_gate(s, tested, gate)
        scale = 1.0 + (s["band_scale"] - 1.0) * prof
        ok = np.isfinite(sd0) & (sd0 > 0)
        if not ok.any():
            out.append(0.0)
            continue
        var1 = (scale * sd0) ** 2 + (move ** 2 if held else (s["shift_sd"] * move) ** 2)
        mean = np.zeros(h) if held else move
        kl = np.log(sd0 / np.sqrt(var1)) + (var1 + mean ** 2) / (2 * sd0 ** 2) - 0.5
        out.append(float(np.max(kl[ok])))
    return out


def within_budget(quantiles: dict[float, list[float]], scenarios: list[dict], tested: set[str] | None = None,
                  gate: bool = True, fit: bool = False) -> tuple[list[dict], dict[str, Any]]:
    """The scenarios with the judgement ones inside the divergence budget, and the measure. Over budget, a call from the lead is
    refused with the probabilities that fit (the bound is linear in them); a harness call has them scaled and says so."""
    kl = divergence(quantiles, scenarios, tested, gate)
    spent = sum(s["probability"] * d for s, d in zip(scenarios, kl) if _judged(s))
    info = {"divergence_nats": round(spent, 4), "budget_nats": DIVERGENCE_BUDGET,
            "branches": [{"name": s["name"], "probability_source": s.get("probability_source", "judgement"),
                          "probability": s["probability"], "divergence_nats": round(d, 4)} for s, d in zip(scenarios, kl)]}
    if spent <= DIVERGENCE_BUDGET + 1e-9:
        return scenarios, info
    k = DIVERGENCE_BUDGET / spent
    fitted = [_floor3(s["probability"] * k) if _judged(s) else s["probability"] for s in scenarios]
    if any(f <= 0 for f, s in zip(fitted, scenarios) if _judged(s)):
        fitted = [max(f, 0.001) if _judged(s) else f for f, s in zip(fitted, scenarios)]
    worst = max((x for x in zip(scenarios, kl) if _judged(x[0])), key=lambda x: x[0]["probability"] * x[1])
    if not fit:
        raise ValueError(
            f"the judgement scenarios move the forecast {spent:.3f} nats from the base (the weighted divergence of each from the "
            f"base distribution); the budget is {DIVERGENCE_BUDGET} while judgement has no scored record. The largest is "
            f"{worst[0]['name']!r} ({worst[1]:.2f} nats at {worst[0]['probability']:g}). Send the same scenarios with these "
            "probabilities: " + "; ".join(f"{s['name']} {f:g}" for f, s in zip(fitted, scenarios))
            + ", or a smaller shift where the evidence supports one, or a shift that builds: a held shift counts at its full "
            "size wherever it applies, and the band is narrowest in the first months, so a shift that starts at full size in month 1 "
            "costs the most. Give it start, ramp (steps to reach the full shift) and end where the evidence puts it")
    capped = []
    for f, s in zip(fitted, scenarios):
        if abs(f - s["probability"]) >= 1e-9:
            capped.append({"name": s["name"], "stated": s.get("stated_probability", s["probability"]), "applied": f})
            s.setdefault("stated_probability", s["probability"])
            s["probability"] = f
    info["divergence_nats"] = round(sum(s["probability"] * d for s, d in zip(scenarios, kl) if _judged(s)), 4)
    info["scaled_to_budget"] = capped
    for b, s in zip(info["branches"], scenarios):
        b["probability"] = s["probability"]
    return scenarios, info


def tail_move(base: dict[float, list[float]], mixed: dict[str, list[float]]) -> float:
    """The largest move of the 10th or 90th percentile, as a share of the base 10-90 width at that step."""
    b10, b90 = np.asarray(base[0.1], float), np.asarray(base[0.9], float)
    m10, m90 = np.asarray(mixed["0.1"], float), np.asarray(mixed["0.9"], float)
    w = b90 - b10
    ok = np.isfinite(w) & (w > 0)
    if not ok.any():
        return 0.0
    return float(np.max(np.maximum(np.abs(m10 - b10), np.abs(m90 - b90))[ok] / w[ok]))


def held_by_gate(s: dict, tested: set[str] | None, gate: bool = True) -> bool:
    """True when a scenario's shift may not move the centre. A shift moves it only when the scenario names a driver that
    ``driver_scan`` adopted in this mission (out of sample, against its benchmark). Any other shift, including an event with
    no driver, is held: its mean is not applied and its uncertainty is kept instead."""
    if not gate:
        return False
    names = {t.lower() for t in (tested or set())}
    return not (s.get("driver") and s["driver"].lower() in names)


def mix(quantiles: dict[float, list[float]], scenarios: list[dict], *, n: int = 20000, seed: int = 0,
        floor: float | None = None, tested: set[str] | None = None, gate: bool = True) -> dict[str, Any]:
    """The scenario-weighted distribution. ``quantiles`` holds the base pack's knots {0.1: [...], 0.5: [...], ...} (0.5 is
    required); ``scenarios`` come from ``validate``. ``floor`` clips draws (0 for a rate or a price that cannot go below).
    ``tested`` holds the ids of drivers adopted out of sample in this mission. A scenario whose driver is not in it is held
    (Motivation, owner 2026-12-07: a driver may move the centre only after it beats a named benchmark out of sample): its
    shift is not added to the centre, and a zero-mean spread of its full size is added instead. ``gate=False`` restores the
    unconditional shift. Returns point (median), the OUT_LEVELS quantiles, each scenario's median path and the weighted
    last-step shift that was applied."""
    q = {float(k): np.asarray(v, float) for k, v in quantiles.items()}
    if 0.5 not in q:
        raise ValueError("the base forecast needs its median")
    h = q[0.5].size
    rng = np.random.default_rng(seed)
    u = rng.uniform(0.0005, 0.9995, n)
    base = _base_draws(q, u)
    median = q[0.5]
    probs = np.array([s["probability"] for s in scenarios] + [max(0.0, 1 - sum(s["probability"] for s in scenarios))])
    pick = rng.choice(len(probs), size=n, p=probs / probs.sum())
    out = base.copy()
    per: list[dict] = []
    for j, s in enumerate(scenarios):
        rows = pick == j
        prof = _profile(h, s["start"], s["ramp"], s["end"])
        if s["kind"] == "path":
            full = np.asarray(s["shift_path"], dtype=float)
        else:
            full = s["shift"] if s["kind"] == "level" else s["shift"] / 100.0 * median
        held = held_by_gate(s, tested, gate)
        if held:
            # Held: no mean move. The shift's size is kept as a zero-mean spread, one draw per path (a path stays high or low).
            z = rng.standard_normal(int(rows.sum()))
            shift = np.outer(z, np.abs(prof * full))
            applied = np.zeros_like(full)
        else:
            noise = 1.0 + s["shift_sd"] * rng.standard_normal(int(rows.sum()))
            shift = np.outer(noise, prof * full)
            applied = full
        # Round 20261130-221938 (AURATE): a one-month "RBA holds through December" scenario carried band_scale 0.5 and the market's
        # 89% probability. The scale was applied at every step, so 89% of the paths had their five-year spread halved and the
        # delivered 10-90% range (3.27 to 6.45) was about half the base band (1.60 to 7.41). The scale acts inside the
        # scenario's window, with the same ramp and fade as its shift, and the spread is the base spread elsewhere.
        scale_t = 1.0 + (s["band_scale"] - 1.0) * prof
        spread = (base[rows] - median[None, :]) * scale_t[None, :]
        out[rows] = median[None, :] + spread + shift
        cond = median + prof * applied
        per.append({"name": s["name"], "probability": s["probability"],
                    **({"stated_probability": s["stated_probability"]} if "stated_probability" in s else {}),
                    "probability_source": s.get("probability_source", "judgement"), "median": cond.tolist(),
                    "last_shift": float((prof * applied)[-1]), "stated_last_shift": float((prof * full)[-1]),
                    "gated": held, "driver": s.get("driver", ""), "start": s["start"], "why": s["why"],
                    "evidence": s.get("evidence", "")})
    if floor is not None:
        out = np.maximum(out, floor)
    qs = np.quantile(out, OUT_LEVELS, axis=0)
    levels = {f"{lv:.1f}": qs[i].tolist() for i, lv in enumerate(OUT_LEVELS)}
    weighted = float(sum(p["probability"] * p["last_shift"] for p in per))
    return {"point": levels["0.5"], "quantiles": levels, "scenarios": per, "weighted_last_shift": weighted,
            "base_case_probability": float(probs[-1]), "draws": n}
