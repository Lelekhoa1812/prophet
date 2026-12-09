"""driver_scan: score the domain's named outside drivers against the target series with the control lab.

Motivation vs Logic
Motivation (round 20261128-110827; owner decision 2026-11-28, "Both"): AUUNEMP and SPX never tested a driver although the
blocking checks named the step on every refused finish. The harness now runs this tool itself once the target series is
saved, and the model is also offered it. The model interprets the verdicts; it does not have to assemble them.
Logic: the domain and place are read from the goal (driver_families). Each candidate (opendata.driver_series) is fetched
through market._get (netguard, size and time caps), aligned to the target's own dates with a one-period lag, and the target
is cut to the periods where the driver has a value. control_lab's run_lab then scores TimesFM with that driver as a past
covariate against TimesFM without it, on the same rolling origins (MASE gain, pinball gain, wins, Holm-adjusted decision).
The scoring horizon is the requested one, halved until the overlap holds enough folds. A driver that cannot be fetched or is
too short is listed with its reason. Every number is measured on the fetched series; nothing is assumed.
Round 20261128-125459: GOLD adopted the dollar index, then passed it to forecast_report as a future covariate (which needs
values for the forecast months nobody has) and failed twice. An adopted driver is a past covariate on the target cut to the
driver's span, so the scan now saves exactly that file (the cut target with its dates and each adopted driver, aligned
and lagged as scored) in a sandbox run and returns how to call forecast_report with it.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from prophet_agent.forecast.lab import MAX_HORIZON, run_lab
from prophet_agent.opendata import driver_series as ds
from prophet_agent.opendata import market
from prophet_agent.opendata.market_benchmark import parse_close
from prophet_agent.research import driver_families as dfam
from prophet_agent.runtime.runner import Tool
from prophet_agent.forecast.discovery import ADOPT_Q, bh_adjust, confirm_held_out, expected_false_adoptions
from prophet_agent.sandbox.runner import run_python
from prophet_agent.tools.lab_tool import _LazyEngine, _timesfm
from prophet_agent.tools.series_io import SOURCE_HELP, resolve_series, run_dates

ALLOWED = {"source", "goal", "horizon"}
MIN_OVERLAP = 24
MAX_DRIVERS = 16     # the registered catalogue's size per domain (driver_series.CANDIDATES); the false-discovery step spans all


ADOPTED_OUT = "out/series_drivers.json"
SAVE_CODE = '''
import json
import pandas as pd
import prophet_lib as pl

doc = json.load(open("in/adopted.json", encoding="utf-8"))
pl.save_series({{doc["name"]: pd.Series(doc["values"], index=pd.to_datetime(doc["dates"]))}}, "{out}",
               covariates=doc["covariates"])
print(json.dumps({{"points": len(doc["values"]), "covariates": sorted(doc["covariates"])}}))
'''


def _save_adopted(name: str, dates: list[str], target: list[float], covs: dict[str, list]) -> dict:
    """Save the target cut to the span every adopted driver covers, with those drivers as past covariates."""
    start = max(next(k for k, v in enumerate(c) if v is not None) for c in covs.values())
    doc = {"name": name, "dates": [str(d)[:10] for d in dates[start:]], "values": target[start:],
           "covariates": {k: [float(v) for v in c[start:]] for k, c in covs.items()}}
    res = run_python(SAVE_CODE.format(out=ADOPTED_OUT), timeout_s=60, mem_mb=1536,
                     files={"in/adopted.json": json.dumps(doc).encode("utf-8")})
    if not res.ok:
        raise ValueError("the adopted drivers could not be saved: " + (res.stderr.strip()[-300:] or "timed out"))
    return {"source": {"run_id": res.run_id, "file": ADOPTED_OUT, "name": name}, "past_covariates": sorted(covs),
            "points": len(doc["values"]), "from": doc["dates"][0]}


def _fetch(url: str) -> bytes:
    return market._get(url, timeout_s=market.DEFAULT_TIMEOUT_S, resolver=None)[0]


def _last_value(rows) -> float | None:
    """The driver's latest observation, in its own units, so a driver table quotes the value the scan read.

    Round 20261209-174751 (GOLD 58e0f576): the answer's driver table gave each FRED driver's current level (real yield 2.18%,
    dollar index 119.6, M2 $21.4T); the scan printed only the date of the last point, so five levels came from nowhere."""
    try:
        v = float(rows[-1][1])
    except (IndexError, TypeError, ValueError):
        return None
    return round(v, 4) if v == v else None


def _verdict(res: dict) -> dict:
    row = next((r for r in res.get("table", []) if r.get("name") == "with_covariates"), None)
    if row is None:
        why = next((s.get("reason") for s in res.get("skipped", []) if s.get("candidate") == "with_covariates"), None) or \
            next((f.get("error") for f in res.get("failed", []) if f.get("candidate") == "with_covariates"), "not run")
        return {"decision": "not scored", "reason": str(why)[:200]}
    return {"mase_gain_pct": row.get("gain_pct"), "pinball_gain_pct": row.get("pinball_gain_pct"), "wins": row.get("wins"),
            "folds": res.get("fold_count"), "decision": row.get("decision"), "interval_pct": row.get("interval_pct"),
            "p_value": row.get("wilcoxon_p"), "fold_diffs": row.get("fold_diffs")}


def _score(values: list[float], cov: list[float], name: str, horizon: int, engine: Any) -> tuple[dict, int]:
    h = horizon
    last_err = None
    while h >= 1:
        try:
            res = run_lab(values, h, engine, ["with_covariates"], past_covariates={name: cov})
            return res, h
        except ValueError as exc:
            last_err = exc
            if "needs at least" not in str(exc) and "folds" not in str(exc):
                raise
            h //= 2
    raise ValueError(str(last_err))


def _adjust_family(scored: list[dict]) -> dict:
    """Benjamini-Hochberg q-values over every driver with a p-value; a lab adoption stays only at q <= ADOPT_Q.

    Mission 11: the lab's Holm step spans one treatment per call, so nothing corrected across the drivers scanned."""
    q = bh_adjust([s["verdict"].get("p_value") for s in scored])
    dropped = []
    for s, qv in zip(scored, q):
        s["verdict"]["q_value"] = None if qv is None else round(qv, 4)
        if s["verdict"].get("decision") == "adopt" and qv is not None and qv > ADOPT_Q:
            s["verdict"]["decision"] = "no evidence"
            s["verdict"]["reason"] = (f"lab adoption (p {s['verdict'].get('p_value')}) does not survive the false-discovery "
                                      f"correction across {sum(v is not None for v in q)} drivers tested (q {qv:.3f} > {ADOPT_Q})")
            dropped.append(s["id"])
    # M11-3: an adoption that survived the correction is confirmed on the latest folds, the period after the earlier ones it was
    # chosen on; one that does not help there is dropped.
    unconfirmed = []
    for s in scored:
        v = s["verdict"]
        if v.get("decision") != "adopt":
            continue
        held = confirm_held_out(v.get("fold_diffs"))
        v["held_out"] = held
        if not held["confirmed"]:
            v["decision"] = "no evidence"
            v["reason"] = f"adopted on the whole walk-forward but not confirmed on the latest folds: {held['reason']}"
            unconfirmed.append(s["id"])
    tested = sum(v is not None for v in q)
    return {"tested": tested, "adopted": sum(s["verdict"].get("decision") == "adopt" for s in scored), "q_limit": ADOPT_Q,
            "dropped_by_correction": dropped, "dropped_by_held_out": unconfirmed,
            "expected_false_adoptions_uncorrected": expected_false_adoptions(tested)}


def _run(args: dict, _key: str, engine_factory: Callable[[], Any] | None = None,
         get: Callable[[str], bytes] | None = None, save: Callable[..., dict] | None = None) -> dict[str, Any]:
    extra = sorted(set(args) - ALLOWED)
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: {sorted(ALLOWED)}")
    goal = args.get("goal")
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("goal must be the forecast asked for, in words (it names the target and the place)")
    horizon = args.get("horizon", 12)
    if not isinstance(horizon, int) or isinstance(horizon, bool) or not 1 <= horizon <= MAX_HORIZON:
        raise ValueError(f"horizon must be an integer from 1 to {MAX_HORIZON}, in the series' own periods")
    named = resolve_series({"source": args.get("source")})
    if len(named) != 1:
        raise ValueError(f"score one series at a time; choose with source.name from {[n for n, _ in named][:20]}")
    name, arr = named[0]
    dates = run_dates({"source": args["source"]}, name)
    if not dates or len(dates) != len(arr):
        raise ValueError("the series file holds no dates for this series (or not one per value); save it with its dates "
                         "(prophet_lib.save_series of a dated pandas Series) so drivers can be aligned by date")
    domain, place = dfam.detect(goal), dfam.place_of(goal)
    cands = ds.candidates(domain, place)[:MAX_DRIVERS]
    if not cands:
        raise ValueError(f"no named driver series for the domain {domain!r}; test drivers by hand (download them, save "
                         "them as covariates with the series, and score them with control_lab with_covariates)")
    fetch = get or _fetch
    engine = _LazyEngine(engine_factory or _timesfm)
    target = [float(v) for v in arr]
    scored, not_scored, aligned_by_id = [], [], {}
    for c in cands:
        if c.get("id") == "USEPUINDXM":
            not_scored.append({**c, "reason": "not scored: this scan does not load point-in-time EPU vintages"})
            continue
        try:
            body = fetch(c["url"])
            if c.get("format") == "rba":
                from prophet_agent.opendata.market_benchmark import parse_f1
                rows = parse_f1(body).get(c["id"]) or []
                if not rows:
                    raise ValueError(f"the RBA table holds no series {c['id']}")
            else:
                rows = parse_close(body, c["id"])
            rows = ds.shifted(rows, int(c.get("lag_days") or 0))
        except (market.MarketError, ValueError, KeyError) as exc:
            not_scored.append({**c, "reason": f"not fetched: {str(exc)[:150]}"})
            continue
        cov = ds.aligned(dates, rows)
        start = next((k for k, v in enumerate(cov) if v is not None), None)
        if start is None or len(cov) - start < MIN_OVERLAP:
            not_scored.append({**c, "reason": f"overlaps the target for {0 if start is None else len(cov) - start} "
                                              f"periods; {MIN_OVERLAP} are needed"})
            continue
        y, x = target[start:], [float(v) for v in cov[start:]]
        try:
            res, h = _score(y, x, c["id"], horizon, engine)
        except (ValueError, RuntimeError) as exc:
            test = ds.change_corr_test(y, x) if "the lab needs at least" in str(exc) else None
            if test is None:
                not_scored.append({**c, "reason": f"not scored: {str(exc)[:200]}"})
                continue
            # Round 20261129-232627 (VNUNEMP): 26 aligned quarters, one short of the lab's six folds, so no driver was
            # measured at all. The lagged change correlation with a permutation p-value is what these points can show.
            corr = test["change_corr"]
            direction = "none" if abs(corr) < 0.1 or test["p_value"] > 0.1 else ("up" if corr > 0 else "down")
            scored.append({**c, "from": dates[start][:10], "to": dates[-1][:10], "points": len(y), "horizon_scored": None,
                           "lag_periods": ds.LAG_PERIODS, "change_corr": corr, "direction": direction,
                           "data_last": rows[-1][0], "last_value": _last_value(rows),
                           "verdict": {"decision": "association_only", "p_value": test["p_value"],
                                       "permutations": test["permutations"],
                                       "reason": f"too few points for the control lab ({str(exc)[:120]}); the lagged change "
                                                 f"correlation {corr} has a permutation p-value of {test['p_value']} "
                                                 f"over {test['changes']} changes: a lead-lag association, not a forecast gain, "
                                                 "and never adopted"}})
            continue
        aligned_by_id[c["id"]] = cov
        corr = ds.change_corr(y, x)
        direction = "none" if corr is None or abs(corr) < 0.1 else ("up" if corr > 0 else "down")
        scored.append({**c, "from": dates[start][:10], "to": dates[-1][:10], "points": len(y), "horizon_scored": h,
                       "lag_periods": ds.LAG_PERIODS, "change_corr": corr, "direction": direction,
                       "data_last": rows[-1][0], "last_value": _last_value(rows), "verdict": _verdict(res)})
    family = _adjust_family(scored)
    won = [s["id"] for s in scored if s["verdict"].get("decision") == "adopt"]
    use = None
    if won:
        try:
            use = (save or _save_adopted)(name, list(dates), target, {i: aligned_by_id[i] for i in won})
        except (ValueError, OSError) as exc:
            not_scored.append({"id": ",".join(won), "reason": f"adopted but not saved: {str(exc)[:200]}"})
    nxt = ("record each scored driver with driver_map action record (kind 'tested', its family, the verdict and change_corr "
           "as the effect, and its url as evidence); a driver with no evidence of gain is reported as tested and dropped")
    if use:
        nxt += (f"; the adopted drivers {won} are saved with the target in use.source: forecast with forecast_report (and "
                "backtest with backtest_series) on source = use.source with past_covariates = use.past_covariates. They are "
                "past covariates (known only up to now), never future_covariates, whose values for the forecast periods "
                "are not known")
    return {"target": name, "domain": domain, "place": place, "points": len(target), "horizon_requested": horizon,
            "drivers": scored,
            "not_scored": not_scored, "adopted": won, "use": use, "candidates": "with_covariates", "family": family,
            "method": ("each driver is the mean of its observations in each target period, shifted one period later (known "
                       "by the end of the period before); the target is cut to the periods the driver covers; TimesFM with the "
                       "driver as a past covariate is compared with TimesFM alone on the same rolling origins (control lab, "
                       "Holm-adjusted within a driver, then Benjamini-Hochberg across the drivers tested). change_corr is the correlation of period changes of the target and the lagged "
                       "driver; direction is its sign where |corr| >= 0.1."),
            "next": nxt}


def _last(s: dict) -> str:
    v = s.get("last_value")
    return f", last {v:g} on {str(s.get('data_last'))[:10]}" if isinstance(v, (int, float)) else ""


def observe(result: dict) -> dict:
    lines = []
    for s in result.get("drivers", []):
        v = s["verdict"]
        gain = v.get("mase_gain_pct")
        if v.get("decision") == "association_only":
            lines.append(f"{s['family']}: {s['label']} [{s['id']}], {s['points']} periods {s['from']} to {s['to']}{_last(s)}: "
                         f"association only (too few points for the lab), change corr {s['change_corr']}, permutation "
                         f"p {v.get('p_value')} ({s['direction']}); evidence {s['url']}")
            continue
        asked = result.get("horizon_requested")
        # Audit 2026-12-09 (B5, AURATE): a driver scored at horizon 30 for a 60-month forecast was cited as tested for it.
        short = (f" (halved from {asked}: the overlap holds too few folds there; a gain at {s['horizon_scored']} periods is "
                 f"not shown at {asked})" if isinstance(asked, int) and s.get("horizon_scored") and s["horizon_scored"] < asked
                 else "")
        lines.append(f"{s['family']}: {s['label']} [{s['id']}], {s['points']} periods {s['from']} to {s['to']}{_last(s)}, horizon "
                     f"{s['horizon_scored']}{short}: MASE gain {'n/a' if gain is None else f'{gain:+.1f}%'}, pinball "
                     f"{v.get('pinball_gain_pct')}, wins {v.get('wins')}/{v.get('folds')}, {v.get('decision')}; change "
                     f"corr {s['change_corr']} ({s['direction']}); evidence {s['url']}")
    return {"target": result.get("target"), "domain": result.get("domain"), "place": result.get("place"),
            "drivers": lines, "adopted": result.get("adopted"), "use": result.get("use"), "family": result.get("family"),
            "scored": [{"family": s["family"], "id": s["id"], "url": s["url"], "decision": s["verdict"].get("decision"),
                        "direction": s["direction"]} for s in result.get("drivers", [])],
            "not_scored": [f"{n['id']}: {n['reason']}" for n in result.get("not_scored", [])],
            "method": result.get("method"), "next": result.get("next")}


def driver_scan_tool(engine_factory: Callable[[], Any] | None = None,
                     get: Callable[[str], bytes] | None = None, save: Callable[..., dict] | None = None) -> Tool:
    return Tool("driver_scan", lambda args, key: _run(args, key, engine_factory, get, save), idempotent=True,
                doc="driver_scan: fetch the named outside drivers for the target's domain and score each with the control "
                    "lab (with_covariates) against the target",
                title="Driver scan", activity="Testing outside drivers against the target", observe=observe)


DRIVER_SCAN_SPEC = {
    "name": "driver_scan",
    "title": "Driver scan",
    "activity": "Testing outside drivers against the target",
    "description": "Score the outside drivers of the target's domain against the saved target series: up to five named "
                   "series (rates, yields, the dollar, oil, volatility, the place's own labour or rate series) are fetched, "
                   "aligned to the target's dates one period behind (no look-ahead), and each is scored as a past covariate "
                   "of TimesFM against TimesFM alone on the same rolling origins (MASE and pinball gain, wins, decision). "
                   "Each row also gives the correlation of period changes and its direction. Use the rows as tested driver "
                   "findings (driver_map record, kind 'tested', the row's url as evidence).",
    "args": {"source": SOURCE_HELP + " The file must hold the series' dates.",
             "goal": "the forecast asked for, in words; it names the target and the place (domain and place are read from it)",
             "horizon": f"optional integer 1 to {MAX_HORIZON}, the periods to score at (halved until the history holds "
                        "enough folds); default 12"},
}
