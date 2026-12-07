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
            raise ValueError(f"scenario {name!r}: give exactly one of shift (in the series' units, for example 0.25 for "
                             "a quarter-point rate rise), shift_pct (per cent of the base median, for example -8) or "
                             "path_of (a candidate of the combination)")
        if path is not None:
            if (not isinstance(path, list) or len(path) != h
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v) for v in path)):
                raise ValueError(f"scenario {name!r}: shift_path must hold {h} numbers, one per step")
            val = 0.0
        else:
            val = _plain_number(s.get("shift") if has_abs else s.get("shift_pct"))
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not np.isfinite(val):
            raise ValueError(f"scenario {name!r}: the shift must be a number")
        # M10-6: a scenario moves the forecast, and the move comes from somewhere a reader can check.
        if path is None and val == 0:
            raise ValueError(f"scenario {name!r}: a shift of 0 moves nothing; that is the base case. Give the shift the "
                             "event implies, read from a tool output, or hold_at (the value the series holds at, for "
                             "example the current rate for a hold)")
        if path is not None and max(abs(float(v)) for v in path) == 0:
            raise ValueError(f"scenario {name!r}: this path is the delivered median; it moves nothing")
        start = _step_of(s.get("start", 1), dates, name, "start")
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
        raise ValueError(f"the scenario probabilities add to {total:.2f}, which leaves no base case; keep them at most "
                         f"{MAX_SCENARIO_TOTAL:.2f} together. A scenario that holds nearly all the weight is the base case the base "
                         "forecast already carries: drop it, or lower the weights so the departures from the base add to less")
    names = [s["name"].lower() for s in out]
    if len(set(names)) != len(names):
        raise ValueError("each scenario needs its own name")
    return out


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
