"""One tool that forecasts a series with TimesFM 3 and builds the chart, spreadsheet, document and PDF pack.

Motivation vs Logic
Motivation: the user should get the forecast as files they can open, not only as numbers in the chat.
Logic: the forecast comes from the same TimesFM call that the timesfm_forecast tool uses, so the files and the numbers
cannot drift apart. The pack is built inside the sandbox, and the result carries the manifest path so the files can be
verified later. The tool is idempotent: it writes only to a fresh run folder with no external effect.
"""
from __future__ import annotations

import math

from typing import Any

from prophet_agent.artifacts import MAX_PANEL, build_forecast_pack, build_panel_pack
from prophet_agent.forecast.combine import equal_blend
from prophet_agent.forecast.control import CONTROL_ARGS, CONTROL_HELP
from prophet_agent.runtime.contracts import _level_domain, is_level_name
from prophet_agent.runtime.runner import Tool
from prophet_agent.tools.series_io import (SOURCE_HELP, VALUES_HELP, provenance_label, read_series_names, resolve_series,
                                          run_dates, series_provenance, source_covariates, series_digest)
from prophet_agent.tools.timesfm_tool import _run as timesfm_run

MAX_TITLE = 120


def _future_dates(dates: list[str], n: int) -> list[str] | None:
    """The next ``n`` dates, continuing the history's own rhythm (daily, weekly, month-end ...). None when the dates cannot
    be read or the history has no regular step, so a chart never invents a calendar."""
    import pandas as pd
    try:
        idx = pd.DatetimeIndex(pd.to_datetime(dates))
    except (ValueError, TypeError):
        return None
    if len(idx) < 3 or not idx.is_monotonic_increasing:
        return None
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")            # pandas is changing the return type of infer_freq; the string is what is used here
        freq = pd.infer_freq(idx[-min(len(idx), 90):])
    closed = _closed_weekdays(idx)
    if freq in ("B", "C") or (freq is None and closed is not None):
        # A trading-day series: skip the days it is shut (weekends, or one shut day such as a Saturday) and the holidays of
        # the exchange calendar its history follows, when the history shows any.
        from prophet_agent.forecast.calendar import infer_calendar, next_trading_days
        cal = infer_calendar(t.date() for t in idx)
        shut = closed if closed is not None else frozenset({5, 6})
        nxt = pd.DatetimeIndex([pd.Timestamp(d) for d in next_trading_days(idx[-1].date(), n, cal["calendar"], shut)])
    elif freq:
        nxt = pd.date_range(idx[-1], periods=n + 1, freq=freq)[1:]
    else:
        gaps = idx.to_series().diff().dropna()
        step = gaps.median()
        if step <= pd.Timedelta(0) or (gaps != step).mean() > 0.1:
            return None
        nxt = pd.DatetimeIndex([idx[-1] + step * (k + 1) for k in range(n)])
    return [t.strftime("%Y-%m-%d %H:%M") if (t.hour or t.minute) else t.strftime("%Y-%m-%d") for t in nxt]


def _closed_weekdays(idx) -> frozenset[int] | None:
    """The weekdays a daily history almost never trades on: the weekend, or one shut day such as a Saturday. None when the
    history is not a daily calendar of whole days, or no weekday is shut (then the median step decides).

    Live retail e6caf00e (2026-11-23): 633 days of a shop open Monday to Sunday and shut on Saturdays. The old rule wanted
    Monday to Friday only, so the next dates were None and the answer stated no forecast window. The median-step fallback
    also refused the series: its 105 Saturday gaps were 16.6% of the steps, over the 10% cap. A later run of the same shop
    had 603 days with a London holiday calendar and two shutdowns of 5 and 12 days; the first version still refused it.
    """
    import pandas as pd
    if len(idx) < 20 or (idx.hour != 0).any():
        return None
    # A weekday is shut when it is almost never traded: one stray Saturday in a Saturday-shut year does not reopen it.
    expected = len(idx) / 7
    closed = frozenset(d for d in range(7) if (idx.day_of_week == d).sum() < 0.05 * expected)
    if not closed or 7 - len(closed) < 5:
        return None
    # Every gap may skip shut weekdays and holidays or shutdowns (which skip open days too). Gaps that skip an open weekday
    # are the unexplained ones; too many of them means random missing days, and no calendar is invented from those.
    days = idx.normalize()
    unexplained = sum(
        1 for a, b in zip(days[:-1], days[1:])
        if any(int(x.day_of_week) not in closed for x in pd.date_range(a + pd.Timedelta(days=1), b - pd.Timedelta(days=1)))
    )
    return closed if unexplained <= 0.1 * (len(idx) - 1) else None


def _event_spans(args: dict, n: int, horizon: int) -> list[dict]:
    """Known-ahead drivers that are on/off flags, as runs of positions over history plus horizon, to shade on the chart."""
    pool = source_covariates(args)
    out = []
    for name in args.get("future_covariates") or []:
        v = pool.get(name)
        if not isinstance(v, list) or len(v) != n + horizon or not set(v) <= {0, 0.0, 1, 1.0}:
            continue
        spans, start = [], None
        for i, f in enumerate(v + [0]):
            if f and start is None:
                start = i
            elif not f and start is not None:
                spans.append([start, i])
                start = None
        if spans:
            out.append({"name": str(name), "spans": spans})
    return out
ALLOWED_ARGS = {"values", "source", "horizon", "title", "calibrate", "centre", "season", "tilt", "goal"} | CONTROL_ARGS
# GOLD f27de9ee (2026-12-28): the lead copied the pack's own output names back as arguments. They name files the pack
# already writes; they do not change the forecast. A different model name is still refused.
_PACK_FIELD_ARGS = {"chart", "docx", "forecast", "manifest", "notes", "pdf", "subtitle", "unit", "xlsx"}
# Every simple rule backtest_series can name as best, so the pack can deliver the one that won (live retail: the backtest's
# best rule was mean_last_season, the pack refused it, and the planner fell back to naive). "blend" is the equal-weight
# blend of TimesFM and one of those rules, delivered only when this tool's backtest says it wins (see _blend_centre).
CENTRES = ("timesfm", "naive", "drift", "seasonal_naive", "mean_last_season", "blend", "combination")
# Panel-only centres: one model fitted on every series together, set for the whole panel (never inside a per-series dict).
GLOBAL_CENTRES = ("global_gbm", "global_blend")
PANEL_CENTRES = CENTRES + GLOBAL_CENTRES
GLOBAL_NOTE = {"global_gbm": "Centre line from one gradient-boosted model trained on all series together, set by the caller because "
                             "panel_backtest ranked it best (this tool cannot see that backtest). The range is that model's calibrated band.",
               "global_blend": "Centre line: an equal-weight blend of TimesFM 3 and one gradient-boosted model trained on all series "
                               "together, set by the caller because panel_backtest ranked the blend best (this tool cannot see that "
                               "backtest). The range is the average of the two bands."}
GLOBAL_ITEM_NOTE = {"global_gbm": "centre: one model trained on all series together",
                    "global_blend": "centre: equal blend of TimesFM 3 and one model trained on all series together"}
RULE_TEXT = {"momentum": "the recent change, over the last few horizons, extended", "damped_trend": "a damped trend fitted to the history", "recent_drift": "the recent average change extended",
             "mean_reversion": "a pull toward the level of the last five cycles, with the seasonal pattern added back",
             "naive": "the last value repeated", "drift": "the average historical change extended",
             "seasonal_naive": "the value one season back repeated", "mean_last_season": "the average of the last season"}


def _blend_note(centre: dict) -> str:
    """The provenance line for an adopted blend. It says what this tool checked and what that check cannot show.

    Motivation vs Logic
    Motivation: a blend that wins on the windows that chose it is the most flattering claim the pack could make, so the note
    must carry the selection caveat in the same sentence as the win (audit item 21: say only what the tool checked).
    Logic: the note reads the evidence the tool recorded (window count, horizon, MASE of each line) and names the selection.
    It never says "more accurate" without that caveat.
    """
    ev = centre.get("evidence") or {}
    rule = RULE_TEXT[centre["with"]] + (f" (season {centre['season']})" if centre.get("season") else "")
    mase = ev.get("mase") or {}
    figures = (f" (MASE {mase.get('blend')} against {mase.get('timesfm')} for TimesFM 3 and {mase.get(centre['with'])} for the rule)"
               if mase else "")
    return (f"Centre line: an equal-weight blend of TimesFM 3 and {rule}, adopted because this tool's backtest over "
            f"{ev.get('windows')} windows of {ev.get('horizon')} periods, with the pack's settings, found the blend beat both{figures}. "
            "Selected on these windows: the rule and the adoption were both chosen on them, so these figures are optimistic and not "
            "an unbiased test of accuracy. The range is TimesFM 3's band, recentred on the blend.")


def _tilt_rules() -> tuple[str, ...]:
    from prophet_agent.forecast.direction import TILT_RULES
    return TILT_RULES


def _combination_note(centre: dict) -> str:
    """The provenance line for a combined centre: the candidates, their weights, and what the backtest measured."""
    ws = ", ".join(f"{w['name']} {w['weight']:.2f}" for w in sorted(centre.get("weights", []), key=lambda w: -w["weight"]))
    cb = centre.get("combination") or {}
    band = centre.get("band") or {}
    gain = lambda v: "n/a" if v is None else f"{v:+.1f}%"
    widened = (" The band was widened, tail by tail, because its widths would have held "
               f"{band.get('final_band_held_past_errors')} of the past errors." if band.get("widened") else "")
    cal = band.get("calibration") or {}
    calib = (f" On the backtest, {cal['below_p10']:.0%} of outcomes fell below the 10th percentile and {cal['above_p90']:.0%} "
             f"above the 90th (10% each when calibrated); {cal['above_median']:.0%} came in above the median; the band was "
             f"{cal['reading']}." if cal.get("points") else "")
    loc = centre.get("location") or {}
    if loc.get("adopted"):
        thirds = ", ".join(f"{100 * v:+.1f}%" if (centre.get("shrinkage") or {}).get("relative", True) else f"{v:+.3g}"
                           for v in loc.get("shift_by_third") or [])
        calib += (f" The centre was moved by the median past error at each step (learned only from windows complete before "
                  f"each origin), because that lowered the interval score by {-loc['wis_change_pct']:.1f}% on {loc['windows']} "
                  f"windows and took the share of outcomes above the centre from {loc['above_median_before']:.0%} to "
                  f"{loc['above_median_after']:.0%}; the move by horizon third: {thirds}.")
    reg = band.get("regime") or {}
    if reg.get("coverage_by_regime"):
        cov = ", ".join(f"{k} {v:.0%}" for k, v in reg["coverage_by_regime"].items())
        calib += (f" By the {reg.get('index')} at each origin, past bands held {cov} of outcomes; today the index is "
                  f"{reg.get('current') or 'unknown'}" + (", and the band was widened for that regime." if reg.get("widened")
                                                          else "."))
    return (f"Centre line and range: a weighted average of the quantiles of {len(centre.get('weights', []))} candidates "
            f"({ws}), weighted on {centre.get('origins')} backtest origins from {centre.get('first_origin')} and shrunk towards "
            f"equal weights. On those origins the combination's interval score was {gain(cb.get('vs_equal_wis_pct'))} against "
            f"equal weights and {gain(cb.get('vs_best_so_far_wis_pct'))} against picking the best candidate so far; its 10-90 "
            f"band held {cb.get('coverage', float('nan')):.0%} of outcomes.{calib}{widened}")


def _method_note(config: dict, centre: dict | None = None) -> str:
    """One line in the document that says what produced the numbers, so the file is honest on its own."""
    if centre and centre.get("rule") == "combination":
        return _combination_note(centre)
    if centre and centre.get("rule") == "blend":
        return _blend_note(centre)
    if centre and centre.get("rule") in _tilt_rules():
        control = _method_note(config, None)
        return (f"Centre line: {RULE_TEXT[centre['rule']]}. The line from the model was flat, so a trend rule was tried and "
                f"delivered: {centre['reason']}. The range is the model's band, recentred on it. {control}")
    if centre:
        rule = RULE_TEXT[centre["rule"]] + (f" (season {centre['season']})" if centre.get("season") else "")
        # The pack cannot see the backtest, so it says only what it was asked to do (audit item 21).
        return (f"Centre line: {rule}, set for this pack by the caller (the pack does not re-check the backtest that chose it); "
                "the range is TimesFM 3's band, recentred on it.")
    c = config.get("control")
    if not c:
        return "TimesFM 3, default settings, no external drivers."
    parts = []
    if c.get("ignored_points"):
        parts.append(f"{c['ignored_points']} history points ignored")
    if c.get("future_covariates"):
        parts.append("known-ahead drivers: " + ", ".join(c["future_covariates"]))
    if c.get("past_covariates"):
        parts.append("past drivers: " + ", ".join(c["past_covariates"]))
    if c.get("context_points"):
        parts.append(f"last {c['context_points']} points only")
    if c.get("znorm"):
        parts.append("standardised")
    if c.get("symmetric_averaging"):
        parts.append("symmetric averaging")
    return "TimesFM 3: " + "; ".join(parts) + "."


def _health_note(health: dict | None) -> str:
    """A sentence for the document when the forecast is flat or the check found a cause, so the file explains itself."""
    if not health:
        return ""
    v = health.get("verdict")
    if v == "flat_expected":
        return (" The median is close to flat because the history shows no repeating pattern to carry forward; read the shaded "
                "interval, not the line, for how far values can move.")
    if v == "flat_unexpected":
        return " Warning: the history repeats on a cycle that this forecast does not reproduce: " + "; ".join(health.get("causes", [])[:2]) + "."
    if v == "check" and health.get("causes"):
        return " Check: " + "; ".join(health["causes"][:2]) + "."
    if v == "ok" and health.get("median_path_note"):          # a trend with no cycle (panel round 11, CPI)
        return " The median follows the history's trend in a near-straight line; read the shaded interval for how far values can move."
    return ""


# Measured 2026-11-29 (real staging data: Australian unemployment, participation and underemployment rates, the RBA cash
# rate, the gold price; quarterly means; every origin of each long series cut to the 27 points before it): TimesFM's raw
# 10-90 band held 66 % of outcomes eight quarters ahead and 69 % four ahead. Widening it 1.35 times about its median cut the
# 80 % interval score by 3.8 % (eight ahead) and 2.6 % (four ahead), on each of the five series, with coverage 77 % and 80 %.
# At 40 points the gain was 2.0 % on 3 of 5 series (unemployment 5.7 % worse), so the factor is kept to the shortest series.
# A band from the window's own h-step changes, and its union with TimesFM's, did worse on unemployment and the cash rate.
SHORT_SERIES_POINTS = 30
SHORT_SERIES_WIDEN = 1.35


def _short_series_band(fc: dict, values: list[float], args: dict) -> dict:
    """A raw TimesFM band on a series of at most SHORT_SERIES_POINTS points, which no calibration can check, widened by the
    pooled factor SHORT_SERIES_WIDEN about its median (in logs for a price). Unchanged when the band was calibrated, comes
    from a combination, or the series is longer."""
    q = fc.get("quantiles")
    cfg = fc.get("config") or {}
    centre = fc.get("centre") if isinstance(fc.get("centre"), dict) else {}
    if (len(values) > SHORT_SERIES_POINTS or not isinstance(q, dict) or "0.5" not in q
            or cfg.get("band_source") in ("calibrated", "checked") or centre.get("rule") in ("combination", "blend")):
        return fc
    import numpy as np
    from prophet_agent.research import driver_families as dfam
    log = dfam.detect(str(args.get("goal") or args.get("title") or "")) in ("precious_metal", "equity_index", "commodity",
                                                                            "currency", "housing", "crypto", "single_stock")
    med = np.asarray(q["0.5"], dtype=float)
    k = SHORT_SERIES_WIDEN
    if log and (med <= 0).any():
        log = False
    nonneg = min(values) >= 0
    out = {}
    for key, vals in q.items():
        v = np.asarray(vals, dtype=float)
        if log and (v > 0).all():
            w = med * (v / med) ** k
        else:
            w = med + k * (v - med)
        if nonneg:
            w = np.clip(w, 0, None)
        out[key] = [round(float(x), 6) for x in w]
    note = (f"the series has {len(values)} points, too few to calibrate the band on its own past, so TimesFM's 10-90 band "
            f"was widened {k} times about its median: on five long series cut to 27 points this held 77 per cent of outcomes "
            "eight steps ahead against 66 per cent raw, and scored better on each")
    return {**fc, "quantiles": out, "config": {**cfg, "band_source": "short_series_widened"},
            "band_widening": {"factor": k, "points": len(values), "note": note}}


def panel_series(pack_input: dict) -> list[dict]:
    """The series of a panel pack, chart-ready: name, history, centre line and 10 to 90 band, as the pack drew them. The results
    view draws one interactive chart per series from a picker, so a panel run is not only its static grid picture."""
    rows = pack_input.get("series") if isinstance(pack_input, dict) else None
    if not isinstance(rows, list):
        return []
    # The source is the pack's own record for the run, and None when it recorded none: a series is never given a source it lacks.
    label = pack_input.get("history_label") if isinstance(pack_input, dict) else None
    label = label if isinstance(label, str) and label.strip() else None
    out = []
    for s in rows[:MAX_PANEL]:
        if not isinstance(s, dict) or not all(isinstance(s.get(k), list) for k in ("history", "point", "q10", "q90")):
            continue
        band = s.get("band_config") if isinstance(s.get("band_config"), dict) else None
        out.append({"name": str(s.get("name") or ""), "history": s["history"], "point": s["point"],
                    "q10": s["q10"], "q90": s["q90"], "provenance_label": label, "config": band})
    return out


_BAND_KEYS = ("band_source", "band_coverage", "band_windows")


def panel_band(fc: dict) -> dict | None:
    """The band a panel series is drawn with, as the chart reads it. None when the forecast records no band source, so the
    chart says the band was not recorded rather than guessing."""
    cfg = band_config(fc) or {}
    band = {k: cfg[k] for k in _BAND_KEYS if cfg.get(k) is not None}
    if "band_source" in band:
        return band
    # Live, 30 December 2026: a panel drawn with TimesFM's own quantiles showed "band source not recorded", though the
    # forecast's config records the band's basis.
    recorded = cfg.get("band") if isinstance(cfg.get("band"), dict) else {}
    return {"band_source": "raw"} if recorded.get("basis") == "TimesFM quantiles" and not fc.get("centre") else None


def band_config(fc: dict) -> dict | None:
    """The forecast's config with where its delivered band came from, for the chart's caption.

    Audit 2026-12-22: only the calibrated TimesFM band was recorded in the config, so the combination's band, scored on past
    windows (86 per cent held over 28 windows on Bitcoin), was captioned "raw TimesFM band, not yet checked against past
    forecasts". Read from the stored centre, so forecasts made before this are captioned right as well."""
    cfg = fc.get("config") if isinstance(fc.get("config"), dict) else None
    centre = fc.get("centre") if isinstance(fc.get("centre"), dict) else {}
    band = centre.get("band") if isinstance(centre.get("band"), dict) else {}
    if centre.get("rule") in ("global_gbm", "global_blend"):    # the pooled model's quantiles, alone or averaged in
        return {**(cfg or {}), "band_source": "pooled" if centre["rule"] == "global_gbm" else "pooled_blend"}
    if centre.get("rule") == "combination":
        windows = (band.get("calibration") or {}).get("windows") if isinstance(band.get("calibration"), dict) else None
        return {**(cfg or {}), "band_source": "combination", "band_coverage": band.get("coverage_scored"),
                "band_windows": windows if windows is not None else centre.get("origins")}
    if centre.get("rule") and (cfg or {}).get("band_source") is None:
        return {**(cfg or {}), "band_source": "recentred"}
    return cfg


def _drawn_line(fc: dict, args: dict, period: int | None = None) -> Any:
    """How to redraw the delivered centre line from an earlier history, for calibration; None when the line is TimesFM's own."""
    import numpy as np

    from prophet_agent.forecast import direction
    centre = fc.get("centre") if isinstance(fc.get("centre"), dict) else {}
    rule, season = centre.get("rule"), _season_arg(args)
    if rule == "blend":
        return lambda hist, median: equal_blend(median, _rule_line(hist, len(median), centre["with"], season)[0])
    if rule in ("naive", "seasonal_naive", "mean_last_season", "drift"):
        return lambda hist, median: _rule_line(hist, len(median), rule, season)[0]
    if rule:
        return lambda hist, median: direction._path(rule, np.asarray(hist, dtype=float), len(median), period)
    return None


def _calibrated(fc: dict, values: list[float], args: dict, period: int | None = None) -> dict:
    """The forecast with its band replaced by the calibrated one when the held-out test says that is closer to 80 percent.
    The point forecast is never changed. When calibration cannot run (too short a series) the raw band stays and says so.
    The check is made around the line that is drawn, whichever rule drew it."""
    from prophet_agent.forecast.calibrate import calibrate
    from prophet_agent.forecast.control import build_control
    from prophet_agent.forecast.timesfm import TimesFMEngine
    from prophet_agent.tools.series_io import source_covariates
    horizon = len(fc["point"])
    try:
        control = build_control(args, len(values), horizon, source_covariates(args))
        if control.future or control.past:
            raise ValueError("calibration with covariates is not supported")
        line = _drawn_line(fc, args, period)
        res = calibrate(values, horizon, engine=TimesFMEngine.get(), control=control, **({"line": line} if line else {}))
    except ValueError as exc:
        return {**fc, "interval_calibration": {"applied": False, "reason": str(exc)[:200]}}
    info = {"applied": res["recommend"] == "use_calibrated", "raw_heldout_coverage": res["heldout_coverage_raw"],
            "calibrated_heldout_coverage": res["heldout_coverage_calibrated"], "scales": res["scales_by_horizon_third"],
            "reason": res["reason"]}
    if not info["applied"]:
        if info["raw_heldout_coverage"] is None:          # intermittent demand: its own band, which this check does not score
            return {**fc, "interval_calibration": info}
        return {**fc, "interval_calibration": info, "config": {
            **(fc.get("config") or {}), "band_source": "checked", "band_coverage": info["raw_heldout_coverage"],
            "band_windows": res.get("tested_on")}}
    # The chart caption says the band is calibrated only when the config says so (A7-13, web Results.tsx bandSource).
    config = {**(fc.get("config") or {}), "band_source": "calibrated",
              "band_coverage": info["calibrated_heldout_coverage"], "band_windows": res.get("tested_on")}
    return {**fc, "quantiles": res["calibrated"]["quantiles"], "interval_calibration": info, "config": config}


def _rule_line(values: list[float], h: int, which: str, season: int | None) -> tuple[Any, int | None]:
    """A simple rule's centre line over the horizon, and the season it used (None for the rules without one).

    Motivation vs Logic
    Motivation: the delivered line must be the line the backtest scored, so each rule is computed in exactly one place.
    Logic: naive repeats the last value; the seasonal rules use the same season choice as backtest_series; drift extends the
    average change over the history. The single centre and the blend both read their rule from here.
    """
    import numpy as np
    last = float(values[-1])
    if which == "naive":
        return np.full(h, last), None
    if which in ("seasonal_naive", "mean_last_season"):
        # The same rules and the same season choice as the backtest, so the delivered line is the one that was scored. The
        # backtest measures an unset season on the history before its first test window (backtest_season); measuring it on the
        # whole history here gave season 7 where the backtest scored season 1 (audit: report_tool.py:225-226, 40 of 40 probes).
        from prophet_agent.forecast.rolling import DEFAULT_ORIGINS, _mean_last, _snaive, backtest_season
        x = np.asarray(values, dtype=float)
        m, _ = backtest_season(x, h, DEFAULT_ORIGINS, season)
        return (_snaive(x, h, m) if which == "seasonal_naive" else _mean_last(x, h, m)), m
    slope = (float(values[-1]) - float(values[0])) / max(len(values) - 1, 1)   # drift: the average change, extended
    return last + slope * np.arange(1, h + 1), None


def _centre(fc: dict, values: list[float], which: str, season: int | None = None, *, rule: str | None = None,
            evidence: dict | None = None) -> dict:
    """The forecast with its centre line replaced by a simple rule (the band stays TimesFM's, shifted to the new centre so the
    band keeps its width around it). ``which`` = "blend" puts the equal-weight blend of TimesFM's centre and ``rule`` as the
    centre; its evidence is the backtest that _blend_centre ran. Records what was done.

    Motivation vs Logic
    Motivation: the caller can ask for a simple rule; the pack must draw it and say exactly what it is.
    Logic: the rule's line comes from _rule_line. For a single rule the centre is that line. For the blend the centre is the
    plain mean of TimesFM's centre and that line (equal_blend, nothing fitted). Either way the band is shifted by the same
    amount at each step, so its width is kept.
    """
    import numpy as np
    h = len(fc["point"])
    old = np.asarray(fc["point"], dtype=float)
    if which == "blend":
        from prophet_agent.forecast.rolling import EQUAL_BLEND_RULES
        if rule not in EQUAL_BLEND_RULES:
            raise ValueError(f"the blend's rule must be one of {list(EQUAL_BLEND_RULES)}")
        line, m = _rule_line(values, h, rule, season)
        new = equal_blend(old, line)
        centre = {"rule": "blend", "with": rule, **({"season": int(m)} if m else {}),
                  "reason": "the backtest on these windows found the blend beat TimesFM's centre and the rule; the band is "
                            "TimesFM's, recentred on the blend", "evidence": evidence}
    else:
        new, m = _rule_line(values, h, which, season)
        centre = {"rule": which, **({"season": int(m)} if m else {}),
                  "reason": "the caller set this simple rule as the centre line; the band is TimesFM's, recentred on the rule"}
    shift = new - old
    q = {k: [round(float(v) + float(d), 4) for v, d in zip(vals, shift)] for k, vals in fc["quantiles"].items()}
    return {**fc, "point": [round(float(v), 4) for v in new], "quantiles": q, "timesfm_point": fc["point"],
            "centre": centre}


def _blend_centre(fc: dict, values: list[float], args: dict) -> dict:
    """The equal-weight blend of TimesFM's centre and the best simple rule, delivered only when this tool's own backtest over
    the same windows says it beats both. Otherwise the centre stays TimesFM's, and blend_check says why.

    Motivation vs Logic
    Motivation: a blend that is never checked is an opinion, and one checked on the windows it then claims to win is a
    selection. The report runs the check itself, so the line it draws is the line it scored, and it says what was selected.
    Logic: intermittent demand is not blended, because its centre is expected demand and the backtest scores the median.
    Otherwise run rolling_backtest with the pack's season and control and the blend switched on, and deliver the blend only
    when its centre_choice says it wins. A series too short to backtest keeps TimesFM's centre and says why.
    """
    if "median_point" in fc:
        return {**fc, "blend_check": {"adopt": False, "reason": "intermittent demand: the centre is expected demand, which the "
                                                                 "blend was not scored on"}}
    from prophet_agent.forecast.control import build_control
    from prophet_agent.forecast.rolling import rolling_backtest
    from prophet_agent.tools.series_io import source_covariates
    season = _season_arg(args)
    h = len(fc["point"])
    try:
        control = build_control(args, len(values), h, source_covariates(args))
        name = str((args.get("source") or {}).get("name") or "series") if isinstance(args.get("source"), dict) else "series"
        dates = run_dates(args, name) if args.get("source") else None
        bt = rolling_backtest(values, h, season=season, control=control, blend_centre=True, dates=dates)
    except ValueError as exc:
        return {**fc, "blend_check": {"adopt": False, "reason": str(exc)[:200]}}
    ce = bt["centre_choice"]
    if not ce["adopt"]:
        return {**fc, "blend_check": ce}
    return {**_centre(fc, values, "blend", season, rule=ce["rule"], evidence=ce), "blend_check": ce}


MAX_COMBINATION_ORIGINS = 120


def _engine() -> Any:
    from prophet_agent.forecast.timesfm import TimesFMEngine
    return TimesFMEngine.get()


def _fetch(url: str) -> bytes:
    from prophet_agent.opendata import market
    return market._get(url, timeout_s=45.0, resolver=None)[0]


def _rule_fallback(fc: dict, values: list[float], args: dict, reason: str, notes: list) -> dict | None:
    """When the combination cannot be scored, the centre is the rule the rolling backtest ranks above TimesFM, if any.

    Motivation (round 20261129-232627, VNUNEMP): 27 quarters at 8 steps left no room for the combination's five origins, so
    the pack kept TimesFM's centre; backtest_series on the same series ranked naive first (MASE 0.043 against 0.179), the
    baseline check blocked every answer, and the mission ended partial with the switch never made.
    Logic: the same rolling backtest backtest_series runs (12 origins, the series' season); when its best simple rule is a
    centre this report can draw and scores a lower MASE than TimesFM, that rule draws the centre and combination_check says
    why. Otherwise None, and TimesFM's centre stands."""
    from prophet_agent.tools.data_tools import _rolling_with_price
    h = len(fc["point"])
    try:
        name = str((args.get("source") or {}).get("name") or "series") if isinstance(args.get("source"), dict) else "series"
        dates = run_dates(args, name) if args.get("source") else None
        bt = _rolling_with_price(values, h, 12, _season_arg(args), None, False, None, dates=dates)
    except (ValueError, RuntimeError):
        return None
    models = bt.get("models") if isinstance(bt.get("models"), dict) else {}
    best = bt.get("best_baseline")
    tm = (models.get("timesfm") or {}).get("mase")
    bm = (models.get(best) or {}).get("mase") if isinstance(best, str) else None
    ok = all(isinstance(v, (int, float)) and math.isfinite(v) for v in (tm, bm))
    if not (isinstance(best, str) and best in CENTRES and best not in ("timesfm", "combination", "blend") and ok and bm < tm):
        return None
    out = _centre(fc, values, best, _season_arg(args))
    out["centre"] = {**out["centre"], "reason": f"the combination could not be scored on this series; the rolling backtest "
                     f"ranked {best} above TimesFM (MASE {float(bm):.3f} against {float(tm):.3f}), so {best} draws the "
                     "centre; the band is TimesFM's, recentred on it"}
    out["combination_check"] = {
        "adopt": False, "reason": reason, "notes": notes,
        "fallback": {"rule": best, "mase": round(float(bm), 4), "timesfm_mase": round(float(tm), 4),
                     "origins": bt.get("origins"), "horizon": h,
                     "why": "the combination could not be scored on this series; the same rolling backtest as backtest_series "
                            "ranked this rule above TimesFM, so it draws the centre"}}
    return out


def _combination_centre(fc: dict, values: list[float], args: dict, name: str) -> dict:
    """The centre and band from the backtest-weighted combination of every candidate for this target (Mission 10).

    Motivation vs Logic
    Motivation (owner decision 2026-11-28, "earn it on backtest"): TimesFM, the simple rules and the domain's market and
    structural models compete on the same rolling origins, and the combination weighted by that backtest is what is drawn.
    Logic: forecast.candidates builds the candidates from the goal's domain and place; forecast.ensemble scores them on up to
    MAX_COMBINATION_ORIGINS origins one period apart and returns the combined quantiles from the end of the series. A series
    too short for the backtest keeps TimesFM's centre, and combination_check says why.
    """
    import re as _re

    import numpy as np

    from prophet_agent.forecast import candidates as cd
    from prophet_agent.forecast import ensemble as en
    from prophet_agent.research import driver_families as dfam
    h = len(fc["point"])
    goal = str(args.get("goal") or args.get("title") or "")
    domain, place = dfam.detect(goal), dfam.place_of(goal)
    target = ("gold" if _re.search(r"\bgold\b", goal, _re.I) else
              "spx" if _re.search(r"s&p|\bspx\b|sp ?500", goal, _re.I) else "")
    dates = run_dates(args, name)
    if dates is not None and len(dates) != len(values):
        dates = None
    cands, notes, rel = cd.build(values, dates or [], domain=domain, place=place, target=target, engine=_engine(),
                                 fetch=_fetch, season=_season_arg(args), drivers=source_covariates(args))
    labels, regime_name, more = cd.regime_labels(dates or [], domain=domain, place=place, fetch=_fetch)
    notes = notes + more
    n = len(values)
    min_train = max(24, min(60, n // 3))
    room = max(1, n - h - min_train)
    # A policy rate's origins are spread over its whole history instead of the latest ones one period apart. Measured
    # (2026-11-29, RBA F1.1 cash rate, real staging data, the rule combination re-run at 66 and 78 past origins): the latest
    # 120 origins all start between 2011 and 2021, near or at the zero bound, and widened today's upper tail threefold;
    # spread origins cut the interval score by 6.4 per cent at 60 months and 6.5 at 24 with coverage 0.6 to 2.5 points
    # nearer 80. On Australian unemployment (RBA H5) spread origins over-covered (88 per cent) and scored 1 to 2 per cent
    # worse, so they stay the policy rate's alone.
    step = max(1, -(-room // MAX_COMBINATION_ORIGINS)) if domain == "policy_rate" else 1
    try:
        # The risk-regime widening is not applied to a rate that mean-reverts. Measured (2026-11-29, real staging data, the
        # rule combination re-run at 64 to 80 past origins, Australian EPU regimes): on the cash rate (RBA F1.1) at 24 and
        # 60 months the interval score moved +1.5 and 0.0 per cent; on unemployment (RBA H5) at 24 and 12 months +3.7 and
        # +8.7 per cent (+7.2 and +15 at the high-regime origins), for coverage up at most one point. The high-uncertainty
        # windows of these series are mostly 2020-21, at the zero bound, before the 2022 rises. Prices keep it (not measured).
        res = en.run(values, h, cands, n_origins=min(MAX_COMBINATION_ORIGINS, room), step=step,
                     min_train=min_train, relative=rel, regimes=labels, regime_name=regime_name,
                     regime_widen=domain not in cd.MEAN_REVERTING)
    except ValueError as exc:
        fallback = _rule_fallback(fc, values, args, str(exc)[:300], notes)
        return fallback or {**fc, "combination_check": {"adopt": False, "reason": str(exc)[:300], "notes": notes}}
    q = np.asarray(res["forecast"]["quantiles"], dtype=float)
    keys = ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6", "0.7", "0.8", "0.9"]
    quant = {k: [round(float(v), 4) for v in q[:, j]] for j, k in enumerate(keys)}
    first = dates[res["origins"][0]][:10] if dates else f"value {res['origins'][0]}"
    centre = {"rule": "combination", "weights": res["weights"], "candidates": res["candidates"],
              "combination": res["combination"], "equal_weights": res["equal_weights"], "best_so_far": res["best_so_far"],
              "band": res["band"], "location": res.get("location"), "significance": res["significance"],
              "shrinkage": res["shrinkage"],
              "origins": len(res["origins"]), "first_origin": first,
              "notes": notes, "method": res["method"],
              "members_final": {k: [round(float(v), 4) for v in np.asarray(m)[:, 4]] for k, m in res["members"].items()},
              "reason": "every candidate scored on the same rolling origins; the drawn line and band are their weighted "
                        "combination", "figure_label": "measured backtest; the forecast is a model output"}
    return {**fc, "point": quant["0.5"], "quantiles": quant, "timesfm_point": fc["point"], "centre": centre,
            "combination_check": {"adopt": True}}


def _season_arg(args: dict) -> int | None:
    """season is used only by the seasonal centre rules; 1 or absent means "chosen from the data, as the backtest does"."""
    v = args.get("season")
    if v is None:
        return None
    if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 1000:
        raise ValueError("season must be an integer from 1 to 1000 (the cycle the backtest used)")
    return v


def _horizon_within_history(args: dict, named: list) -> str | None:
    """When a dated monthly-or-coarser history cannot be backtested at this horizon, say so. The forecast still runs.

    Motivation (round 20261129-111603, VNUNEMP): the user asked for 24 months; the planner forecast 24 steps of a series of
    27 quarters, 24 quarters to 2032, which no backtest could score. Live GOLD (2026-12-28): 25 monthly points, horizon 12,
    and refusing the pack made the planner retry the same call until the mission stalled. Thin history widens the range;
    it does not cancel a forecast that was asked for. Grain stays a finish check (`grain_matches_request`)."""
    import datetime as _dt
    h = args.get("horizon")
    n = len(named[0][1]) if named else 0
    from prophet_agent.forecast.rolling import MIN_HISTORY, longest_fitting_horizon
    if not isinstance(h, int) or isinstance(h, bool) or n < 3 or n >= MIN_HISTORY + 2 * h:
        return None
    dates = run_dates(args, named[0][0])
    if not dates or len(dates) != n:
        return None
    try:
        d = [_dt.date.fromisoformat(str(x)[:10]) for x in dates]
    except ValueError:
        return None
    step = sorted((b - a).days for a, b in zip(d, d[1:]))[(n - 1) // 2]
    if step < MONTH_DAYS:
        return None
    longest = longest_fitting_horizon(n)
    span = (f"horizon {h} needs at least {MIN_HISTORY + 2 * h} values to be backtested and the series has {n}. The series "
            f"steps every {step} days, so {h} steps run about {h * step / 365.25:.1f} years")
    fit = (f" The longest horizon that fits is {longest}." if longest else " No horizon leaves two test windows on this history.")
    return (span + "." + fit + " The forecast is still delivered; the backtest cannot score this horizon. Ask for more history.")


MONTH_DAYS = 28
MAX_HORIZON_EXTENSION = 12


def _horizon_to_request(args: dict, named: list, today=None) -> tuple[dict, dict | None]:
    """The call with its horizon raised to reach the end of the span the goal asks for, counted from today, and a note.

    Round 20261129-163137 (VNUNEMP): the goal asked for the next two years on 2026-11-29 and the monthly series ended in
    September 2026, so 26 steps were needed; the pack ran 24. The finish check said so on every attempt for 40 minutes and
    the plan never re-ran the forecast. Logic: only for a dated monthly or quarterly series and a goal that names one span
    ("next 2 years", "24 months ahead"): the steps from the last observation's month (or quarter) to the month (or quarter)
    today plus the span falls in. The horizon is only ever raised, by at most MAX_HORIZON_EXTENSION steps, and not when the
    raised horizon could not be backtested on this history; otherwise the call is unchanged."""
    import datetime as _dt
    h, goal = args.get("horizon"), str(args.get("goal") or "")
    if not isinstance(h, int) or isinstance(h, bool) or not goal or not named:
        return args, None
    from prophet_agent.runtime.goal import requested_horizon
    req = requested_horizon(goal)
    dates = run_dates(args, named[0][0])
    if req is None or req[1] not in ("month", "quarter", "year") or not dates or len(dates) != len(named[0][1]) \
            or len(dates) < 3:
        return args, None
    try:
        d = [_dt.date.fromisoformat(str(x)[:10]) for x in dates]
    except ValueError:
        return args, None
    step = sorted((b - a).days for a, b in zip(d, d[1:]))[(len(d) - 1) // 2]
    months_per_step = 1 if 28 <= step <= 31 else 3 if 89 <= step <= 92 else None
    if months_per_step is None:
        return args, None
    today = today or _dt.date.today()
    count, unit = req
    months = count * {"month": 1, "quarter": 3, "year": 12}[unit]
    # The span starts in the current period: "the next 24 months" on 29 November 2026 is November 2026 to October 2028, so
    # its last period is the current one plus the requested periods less one (round 20261129-185831 counted one more and
    # ran 25 steps). This is the count horizon_checks expects: the request plus the whole periods missing before today.
    periods = -(-months // months_per_step)
    end_p = (today.year * 12 + today.month - 1) // months_per_step + periods - 1
    last_p = (d[-1].year * 12 + d[-1].month - 1) // months_per_step
    needed = end_p - last_p
    end_m = end_p * months_per_step + months_per_step - 1
    if needed <= h or needed - h > MAX_HORIZON_EXTENSION:
        return args, None
    raised = {**args, "horizon": needed}
    if _horizon_within_history(raised, named):
        return args, None
    end = f"{end_m // 12:04d}-{end_m % 12 + 1:02d}"
    return raised, {"asked": h, "used": needed,
                    "why": f"the goal asks for {count} {unit}(s) from today ({today.isoformat()}), to {end}; the series ends "
                           f"{d[-1].isoformat()}, so {needed} steps reach the end of that span"}


def _run(args: dict, key: str) -> dict[str, Any]:
    args = read_series_names({k: v for k, v in args.items() if k not in _PACK_FIELD_ARGS})
    extra = sorted(set(args) - ALLOWED_ARGS)
    if extra:
        raise ValueError(f"unknown arguments {extra}; allowed: values or source, horizon, title, "
                         f"and the control options {sorted(CONTROL_ARGS)}")
    named = resolve_series(args)
    if len(named) > 1:
        return _panel(args, named, key)
    args, horizon_note = _horizon_to_request(args, named)
    history_note = _horizon_within_history(args, named)
    title = str(args.get("title", "Forecast"))[:MAX_TITLE] or "Forecast"
    centre = args.get("centre", "timesfm")
    if centre not in CENTRES:
        raise ValueError(f"centre must be one of {list(CENTRES)}")
    fc = timesfm_run({k: v for k, v in args.items() if k not in ("title", "calibrate", "centre", "season", "tilt", "goal")}, key)
    if "series" in fc:
        fc = next(iter(fc["series"].values()))
    values = [float(v) for v in named[0][1]]
    if centre == "combination":
        fc = _combination_centre(fc, values, args, named[0][0])
    elif centre == "blend":
        fc = _blend_centre(fc, values, args)
    elif centre != "timesfm":
        fc = _centre(fc, values, centre, _season_arg(args))
    unchecked = fc
    if args.get("calibrate") is True:
        # Audit of round 20261128-173823 (SPX): the band was checked around TimesFM's line and then moved to the rule's, so the label
        # was wrong and was removed. The check now runs on the line that is drawn. The combination scores its own band.
        fc = _calibrated(fc, values, args) if (fc.get("centre") or {}).get("rule") != "combination" else {
            **fc, "interval_calibration": {"applied": False, "reason": "the combination draws its own band, scored on past windows; "
                                                                       "its coverage is under centre.band"}}
    fc = _short_series_band(fc, values, args)
    combined = (fc.get("centre") or {}).get("rule") == "combination"
    if args.get("tilt", True) is not False and not fc.get("median_point") and not combined:
        # A flat line over a repeating history used to skip this step and was drawn flat with a warning (owner, VN quarterly
        # unemployment, 2026-11-27: "look too flat"). The seasonal period now goes to the rules that carry the cycle.
        import numpy as np

        from prophet_agent.forecast.direction import _shifted, tilt
        health = fc.get("health") or {}
        period = _season_arg(args)
        if not period or period < 2:
            period = health.get("period") if isinstance(health.get("period"), int) else None
        fc = tilt(fc, values, period)          # a flat centre gets the best-supported direction, or says why it has none
        if args.get("calibrate") is True and (fc.get("tilt_check") or {}).get("adopt"):
            # The line moved after the band was checked, so the check is made again, on the unchecked band around the new line.
            fc = _calibrated({**fc, "config": unchecked.get("config"), "quantiles": _shifted(
                unchecked["quantiles"], np.asarray(unchecked["point"], dtype=float), np.asarray(fc["point"], dtype=float))},
                values, args, period)
        if health.get("verdict") == "flat_unexpected" and (fc.get("tilt_check") or {}).get("adopt"):
            rule = fc["tilt_check"]["rule"]
            fc = {**fc, "health": {**fc["health"], "verdict": "check", "causes": [
                f"the model's own median missed the {period}-step cycle; the line drawn is {rule.replace('_', ' ')}, which "
                "carries the season and was chosen on backtest windows, not a validated gain"] + list(health.get("causes", []))[1:]}}
    fc = _positive_band(fc, values, args)
    fc = _floor_at_zero(fc, values)
    fc = _health_of_delivered(fc, centre)
    hist_dates = run_dates(args, named[0][0])
    if hist_dates is not None and len(hist_dates) != len(values):
        hist_dates = None
    ahead = _future_dates(hist_dates, len(fc["point"])) if hist_dates else None
    if ahead:
        fc = {**fc, "future_dates": ahead}     # the table's date column, read by observe from the same forecast
    q = fc["quantiles"]
    try:
        hist_label = provenance_label(series_provenance(args))
    except Exception:
        hist_label = "source not recorded"
    pack = build_forecast_pack(history=values, point=fc["point"], q10=q["0.1"], q90=q["0.9"], title=title,
                               note=_method_note(fc["config"], fc.get("centre")) + _health_note(fc.get("health")) + _floor_note(fc),
                               dates=hist_dates if ahead else None, future_dates=ahead,
                               events=_event_spans(args, len(values), len(fc["point"])),
                               ignored=args.get("ignore_ranges"), q30=q.get("0.3"), q70=q.get("0.7"),
                               history_note=history_note or "", history_label=hist_label)
    if not pack.ok:
        raise RuntimeError(f"artefact build failed: {pack.stderr[-500:]}")
    members = (fc.get("centre") or {}).get("members_final") if isinstance(fc.get("centre"), dict) else None
    if members:
        # The combination's candidates, read by scenario_forecast (path_of) to follow one candidate's path.
        import json as _json
        from pathlib import Path as _Path
        target = _Path(pack.workdir) / "data" / "members.json"
        if target.parent.is_dir():
            target.write_text(_json.dumps(members), encoding="utf-8")
    if horizon_note:
        fc = {**fc, "horizon_adjusted": horizon_note}
    if history_note:
        fc = {**fc, "history_note": history_note}
    return {
        "forecast": {**fc, "level": _is_level(args, title), "series_digest": series_digest(named[0][1])},
        "run_id": pack.run_id,
        "manifest": f"{pack.workdir}/manifest.json",
        "files": [{"path": o.path, "sha256": o.sha256, "bytes": o.bytes} for o in pack.outputs],
    }


_RULE_TEXT = RULE_TEXT   # every rule a panel centre may name (live electricity rep8: 'seasonal_naive' raised KeyError)
BY_DAY_MAX = 31      # a horizon up to this many days is printed day by day in the panel view
PANEL_SHOWN = 30     # series with a line of their own in the observation; the rest are counted, and in the files


def _ladder(point: Any, q10: Any, q90: Any) -> dict[str, list[float]]:
    """Nine quantile levels (0.1 .. 0.9, the keys TimesFM's forecast uses) from a band with its point as the middle one.
    The levels between the given ones are linear, so the lines are the band's own."""
    import numpy as np
    levels = [round(0.1 * k, 1) for k in range(1, 10)]
    grid = np.stack([np.interp(levels, [0.1, 0.5, 0.9], [float(a), float(b), float(c)])
                     for a, b, c in zip(q10, point, q90)], axis=1)          # (levels, steps)
    return {f"{lvl:.1f}": [round(float(v), 6) for v in grid[i]] for i, lvl in enumerate(levels)}


def _global_centre(tfm: dict, pooled: dict, mode: str) -> dict:
    """One series of a panel with its centre from the pooled model (``global_gbm``), or the equal-weight blend of that model
    and TimesFM (``global_blend``): the point is the mean of the two, and every quantile level is the mean of the two bands.
    Nothing is fitted here; the pooled forecast comes from global_forecast over the whole panel."""
    import numpy as np
    gq = _ladder(pooled["point"], pooled["q10"], pooled["q90"])
    if mode == "global_gbm":
        return {**tfm, "point": [round(float(v), 6) for v in pooled["point"]], "quantiles": gq, "centre": {"rule": mode}}
    point = 0.5 * (np.asarray(tfm["point"], dtype=float) + np.asarray(pooled["point"], dtype=float))
    q = {k: [round(0.5 * (float(a) + float(b)), 6) for a, b in zip(tfm["quantiles"][k], gq[k])] for k in gq}
    return {**tfm, "point": [round(float(v), 6) for v in point], "quantiles": q, "timesfm_point": tfm["point"],
            "centre": {"rule": mode}}


def _panel_total(fcs: dict[str, dict], horizon: int, withheld: list[str]) -> dict | None:
    """The panel's total over the horizon: the sum of each series' centre-line total, with two bounds for its 80 percent range.

    Motivation vs Logic
    Motivation: the goal asked for one total across the panel, and the pack gave only each series' line, so the answer added
    the numbers by hand.
    Logic: each series' bounds come from total_range, not re-derived. The series' independent half-widths add in quadrature
    (they are taken to miss independently); the together bound is the sum of the series' together bounds. A series whose
    headline total was withheld is still summed, and ``withheld_for`` names it so the reader can see what the sum includes.
    """
    ranges = [total_range(fc) for fc in fcs.values()]
    if not ranges or any(r is None for r in ranges):
        return None
    centre = sum(r["centre"] for r in ranges)
    half = sum(((r["if_days_miss_independently"]["q90"] - r["if_days_miss_independently"]["q10"]) / 2) ** 2 for r in ranges) ** 0.5
    total = {"centre": round(centre, 2), "steps": horizon,
             "if_entities_miss_independently": {"q10": round(centre - half, 2), "q90": round(centre + half, 2)},
             "if_entities_miss_together": {"q10": round(sum(r["if_days_miss_together"]["q10"] for r in ranges), 2),
                                           "q90": round(sum(r["if_days_miss_together"]["q90"] for r in ranges), 2)},
             "note": "the 80 percent range of the panel total lies between these two bounds, under two assumptions (series move "
                     "together; series move independently)"}
    if withheld:
        total["withheld_for"] = withheld
    return total


def _panel_centres(centre: Any, names: list[str]) -> dict[str, str]:
    """The centre rule per series: one rule for every series, or a dict {series name: rule}. Series not named keep TimesFM;
    the result holds only the series whose centre is not TimesFM's."""
    blend_refused = ("on a panel the blend is the pooled model's blend, set for every series at once: pass centre 'blend' or "
                     "'global_blend' as one string, not per series. A per-series blend needs that series on its own with "
                     "forecast_report and centre 'blend'")
    if isinstance(centre, str):
        if centre == "blend":
            raise ValueError(blend_refused)
        if centre in GLOBAL_CENTRES:
            return {}                               # the pooled model is set for the whole panel by _panel
        if centre not in CENTRES:
            raise ValueError(f"centre must be one of {list(PANEL_CENTRES)}, or a dict of series name to rule")
        return {} if centre == "timesfm" else {n: centre for n in names}
    if isinstance(centre, dict):
        unknown = sorted(set(centre) - set(names))
        if unknown:
            raise ValueError(f"centre names series not in the panel: {unknown[:10]}; the panel holds {names[:20]}")
        if "blend" in centre.values():
            raise ValueError(blend_refused)
        bad = {k: v for k, v in centre.items() if v not in CENTRES}
        if bad:
            raise ValueError(f"each centre rule must be one of {list(CENTRES)}; got {bad}")
        return {k: v for k, v in centre.items() if v != "timesfm"}
    raise ValueError(f"centre must be one of {list(PANEL_CENTRES)}, or a dict of series name to rule")


def _panel(args: dict, named: list[tuple[str, Any]], key: str) -> dict[str, Any]:
    """Forecast every series of a panel in one TimesFM call and build one pack for all of them.

    Motivation vs Logic
    Motivation: panel_backtest can rank the pooled gradient-boosted model or its blend first, and the pack must be able to draw
    the line that was ranked.
    Logic: a global centre is one model fitted on every series together (global_forecast), set for the whole panel. Each
    series keeps its own TimesFM health check. The panel total is built from the centre lines and their bands (_panel_total).
    """
    import numpy as np
    names = [n for n, _ in named]
    if len(named) > MAX_PANEL:
        raise ValueError(f"a panel holds up to {MAX_PANEL} series; this file has {len(named)}. Pick up to {MAX_PANEL} with source.name")
    if args.get("calibrate") is True:
        raise ValueError("calibrate applies to one series at a time; build the panel pack without it and calibrate the series that matters")
    used = sorted(k for k in CONTROL_ARGS if args.get(k) not in (None, False, [], {}, ""))
    if used:
        raise ValueError(f"control options {used} apply to one series; build the panel with the defaults, then forecast the series "
                         "that needs them on its own with forecast_report")
    centre_arg = args.get("centre", "timesfm")
    if centre_arg == "blend":
        # panel_backtest's "blend" is the equal-weight mean of the pooled model and TimesFM, which is global_blend here. Live
        # electricity rep10 (2026-11-23): "blend" was refused twice, the pack fell back to TimesFM, and the answer still said
        # the blend was the centre line.
        centre_arg = "global_blend"
    global_mode = centre_arg if isinstance(centre_arg, str) and centre_arg in GLOBAL_CENTRES else None
    rules = {} if global_mode else _panel_centres(centre_arg, names)
    title = str(args.get("title", "Forecast"))[:MAX_TITLE] or "Forecast"
    fcs = timesfm_run({k: v for k, v in args.items() if k not in ("title", "calibrate", "centre", "season", "tilt")}, key)["series"]
    horizon = len(next(iter(fcs.values()))["point"])
    pooled, fit_info = {}, {}
    if global_mode:
        from prophet_agent.forecast.global_gbm import global_forecast
        season = _season_arg(args)
        # One model fitted on every series together. A season of 1 means "chosen from the data" to the rules, which the pooled
        # model does not take, so it is passed as no season.
        pooled = global_forecast({n: np.asarray(v, dtype=float) for n, v in named}, horizon,
                                 season=season if season and season >= 2 else None, report_into=fit_info)
    items, out_fc = [], {}
    for name, arr in named:
        values = [float(v) for v in arr]
        fc = fcs[name]
        rule = rules.get(name, "timesfm")
        if global_mode:
            fc = _global_centre(fc, pooled[name], global_mode)
        elif rule != "timesfm":
            fc = _centre(fc, values, rule, _season_arg(args))
        fc = _floor_at_zero(fc, values)
        out_fc[name] = {**fc, "level": _is_level(args, title)}
        dates = run_dates(args, name)
        if dates is not None and len(dates) != len(values):
            dates = None
        ahead = _future_dates(dates, len(fc["point"])) if dates else None
        item: dict[str, Any] = {"name": name, "history": values, "point": fc["point"],
                                "q10": fc["quantiles"]["0.1"], "q90": fc["quantiles"]["0.9"]}
        if ahead:
            item.update(dates=dates, future_dates=ahead)
        band = panel_band(fc)
        if band:
            item["band_config"] = band
        if global_mode:
            item["centre_note"] = GLOBAL_ITEM_NOTE[global_mode]
        elif rule != "timesfm":
            item["centre_note"] = f"centre: {_RULE_TEXT[rule]}"
        items.append(item)
    ruled = [n for n in names if n in rules]
    flagged = [n for n in names if (out_fc[n].get("health") or {}).get("verdict") in ("check", "flat_unexpected")]
    note = f"{len(named)} series forecast together by TimesFM 3, default settings, no external drivers."
    if global_mode:
        note += " " + GLOBAL_NOTE[global_mode]
        fallback = (fit_info.get("calibration") or {}).get("fallback")
        if fallback:
            note += f" Band calibration: {fallback}."
    if ruled:
        note += " Centre line from a simple rule, where the backtest found it more accurate: " + ", ".join(ruled[:20]) + "."
    if flagged:
        note += " Read the health check for: " + ", ".join(flagged[:20]) + "."
    floored = [n for n in names if out_fc[n].get("floor")]
    if floored:
        note += " Days below zero were floored at zero (history never negative) in: " + ", ".join(floored[:20]) + "."
    withheld = [n for n in names if _headline(out_fc[n])["total"] is None]
    try:
        hist_label = provenance_label(series_provenance(args))
    except Exception:
        hist_label = "source not recorded"
    pack = build_panel_pack(series=items, title=title, note=note, history_label=hist_label)
    if not pack.ok:
        raise RuntimeError(f"artefact build failed: {pack.stderr[-500:]}")
    return {
        "forecast": {"series": out_fc},
        "n_series": len(named),
        # The shortest history and the horizon, so the contracts can tell whether a backtest could ever cover this panel.
        "history_length": min(len(arr) for _, arr in named),
        "horizon": horizon,
        "run_id": pack.run_id,
        "manifest": f"{pack.workdir}/manifest.json",
        "files": [{"path": o.path, "sha256": o.sha256, "bytes": o.bytes} for o in pack.outputs],
        # A level (PM2.5, a price) has no total over series or days: the pack withholds it at source, as the contracts do for
        # the answer. Live Beijing d861b74e (2026-11-23): the planner took this total, 12,222, and wrote 873 as a daily average.
        "panel_total": None if _is_level(args, title) else _panel_total(out_fc, horizon, withheld),
    }


def _panel_observe(result: dict) -> dict:
    items = list(result["forecast"]["series"].items())
    lines = {}
    for name, fc in items[:PANEL_SHOWN]:
        p, q, health = fc["point"], fc["quantiles"], fc.get("health") or {}
        head = _headline(fc)
        rule = (fc.get("centre") or {}).get("rule", "timesfm")
        # The first step's band is in the view too. Live Beijing d1a1d077 (2026-11-23): the view gave only the last step's band,
        # and the answer wrote day-1 bands that were another station's (Aotizhongxin 8.8-131.2; the stored band is 4.5-114.2).
        line = {"point_step_1": p[0], "q10_step_1": q["0.1"][0], "q90_step_1": q["0.9"][0],
                "point_last_step": p[-1], "q10_last_step": q["0.1"][-1], "q90_last_step": q["0.9"][-1],
                "centre": rule, "health": health.get("verdict"),
                "range_vs_centre_pct": range_vs_centre(fc), "centre_line_total": head["total"]}
        if len(p) <= BY_DAY_MAX:
            # Every day's figures, so a table copies each station's own day (live Beijing 0137871e, 2026-11-23: the view gave
            # only the first and last steps, and the table's other days were not in the evidence). Printed to one decimal.
            line["by_day"] = [f"{a:.1f} ({b:.1f} to {c:.1f})" for a, b, c in zip(p, q["0.1"], q["0.9"])]
        if rule != "timesfm":
            # The health check reads TimesFM's own line; with another centre it is not a verdict on the line drawn
            # (live electricity rep14: flat_expected for all 60 clients under the pooled blend).
            line["health_of"] = "TimesFM's line, not the drawn centre"
        if _window(fc):
            line["window"] = _window(fc)
        if head["withheld"]:
            line["total_withheld"] = head["withheld"]
        if health.get("verdict") in ("check", "flat_unexpected") and health.get("causes"):
            line["causes"] = health["causes"][:2]
        lines[name] = line
    cfgs = [fc.get("config") or {} for _, fc in items]
    ctx_used = [c["context_used"] for c in cfgs if isinstance(c.get("context_used"), int)]
    config = {"horizon": len(items[0][1]["point"]) if items else None,
              "context_points": ([min(ctx_used), max(ctx_used)] if ctx_used and min(ctx_used) != max(ctx_used)
                                 else (ctx_used[0] if ctx_used else None)),
              "model": next((c.get("checkpoint") for c in cfgs if c.get("checkpoint")), None)}
    return {"n_series": result["n_series"], "series": lines, "config": config,
            **({"not_shown": len(items) - PANEL_SHOWN} if len(items) > PANEL_SHOWN else {}),
            **({"panel_total": result["panel_total"]} if result.get("panel_total") else {}),
            "run_id": result["run_id"], "files": [f["path"] for f in result["files"]], "manifest": result["manifest"],
            "deliverables": "one chart grid per 12 series (forecast_grid.png and .svg, then forecast_grid_2 and so on), a workbook "
                            "with Summary and Forecast sheets, a report and a PDF, all listed in the manifest; no further build is needed"}


TABLE_FULL = 120     # a horizon up to this many periods is tabulated in full (timesfm_tool._compact thins beyond it)
TABLE_EDGE = 5       # beyond TABLE_FULL, this many rows from each end are shown and the rest are named


def _table(fc: dict) -> dict:
    """The forecast's rows, read from the same arrays the pack writes to out/forecast.json (audit A7-02).

    Motivation vs Logic
    Motivation: the answer printed a table the planner wrote from memory: day 1 showed day 14's band and the totals did not
    match the file. The planner needs each step's own numbers, exactly as they are in the file, so it can quote them.
    Logic: one row per step, with the floats the pack was given (no rounding), so a quoted value equals the file's value.
    A horizon above TABLE_FULL keeps its first and last TABLE_EDGE rows and names the file for the rest.
    """
    point, q = fc["point"], fc["quantiles"]
    dates = fc.get("future_dates")
    periods = _periods(fc)
    rows = []
    for i, p in enumerate(point):
        row = {"step": i + 1, "point": float(p), "q10": float(q["0.1"][i]), "q90": float(q["0.9"][i])}
        if dates:
            row["date"] = dates[i]
        if periods:
            row["period"] = periods[i]
        rows.append(row)
    out = {"file": "out/forecast.json", "columns": ["step", "date", "point", "q10", "q90"] if dates else ["step", "point", "q10", "q90"]}
    # Inflation (2026-12-23): the plan asked for a 70% range, the pack gave this one, and it was called "70%" from then on.
    out["range"] = "q10 to q90 is the 10th to 90th percentile, an 80% range. No other level is made; do not rename it to the one asked for"
    if len(rows) > TABLE_FULL:
        out.update(rows=rows[:TABLE_EDGE] + rows[-TABLE_EDGE:], rows_omitted=len(rows) - 2 * TABLE_EDGE)
    else:
        out.update(rows=rows, rows_omitted=0)
    return out


def _periods(fc: dict) -> list[str] | None:
    """Each forecast step's quarter in words, for a quarterly series; None otherwise."""
    from prophet_agent.forecast.calendar import quarter_names
    ahead = fc.get("future_dates") or []
    last = (fc.get("last_observed") or {}).get("date") if isinstance(fc.get("last_observed"), dict) else None
    names = quarter_names([last, *ahead] if last else list(ahead)) if ahead else None
    return names[-len(ahead):] if names else None


def step_labels(fc: dict) -> list[str] | None:
    """What each forecast step is for: its quarter in words when the series is quarterly, its month ("Dec 2026") when it is monthly,
    else its date; None without dates."""
    import datetime as dt
    ahead = [str(d)[:10] for d in fc.get("future_dates") or []]
    if not ahead or len(ahead) != len(fc.get("point") or []):
        return None
    if (quarters := _periods(fc)):
        return quarters
    try:
        days = [dt.date.fromisoformat(d) for d in ahead]
    except ValueError:
        return ahead
    months = [d.year * 12 + d.month for d in days]
    if len(days) > 1 and all(b - a == 1 for a, b in zip(months, months[1:])):
        return [d.strftime("%b %Y") for d in days]
    return ahead


def _window(fc: dict) -> dict | None:
    """The first and last forecast dates and the step count, so the answer can state the period it covers.

    Motivation vs Logic
    Motivation (live retail e6caf00e, rep9, 2026-11-23): the forecast had its dates, and the table carried them, but no line
    named the window, so the answer stated the total without its period. The window is now a field of its own.
    Logic: the first and last of ``future_dates``; None when the forecast has no dates.
    """
    ahead = fc.get("future_dates")
    if not ahead:
        return None
    out = {"first": ahead[0], "last": ahead[-1], "steps": len(ahead)}
    if (periods := _periods(fc)):
        out.update(first_period=periods[0], last_period=periods[-1])
    return out


def observe(result: dict) -> dict:
    from prophet_agent.tools.timesfm_tool import _compact
    if "n_series" in result:
        return _panel_observe(result)
    # The run id is what proves where the files are: without it the planner cannot cite or re-open the workbook and asks
    # where it went (seen live, as "the forecast workbook could not be found").
    out = {"forecast": _compact(result["forecast"]), "run_id": result["run_id"],
           "files": [f["path"] for f in result["files"]], "manifest": result["manifest"],
           "range_vs_centre_pct": range_vs_centre(result["forecast"]),
           "headline": _headline(result["forecast"]),
           "centre_line_total": _headline(result["forecast"])["total"],
           "total_range_80": total_range(result["forecast"]),
           "table": _table(result["forecast"]),
           "deliverables": "built and listed in the manifest; no further build is needed"}
    if _window(result["forecast"]):
        out["window"] = _window(result["forecast"])
    if result["forecast"].get("horizon_adjusted"):
        out["horizon_adjusted"] = result["forecast"]["horizon_adjusted"]
    if "combination_check" in result["forecast"]:
        out["combination_check"] = result["forecast"]["combination_check"]
    centre = result["forecast"].get("centre")
    if isinstance(centre, dict) and centre.get("rule") == "combination":
        cb = centre.get("combination") or {}
        out["combination"] = {
            "weights": {w["name"]: w["weight"] for w in centre.get("weights", [])},
            # Round 20261129-203444 (GOLD, AUUNEMP): these MASE figures are scaled by the mean one-step change and
            # backtest_series scales by the change over its season in the last ten years, so TimesFM read 3.64 here and 1.09
            # there. The scale is named in each score so the two are not quoted as one measure.
            "scores": [f"{c['name']} ({c['kind']}): WIS {c['wis']:.4g}, MASE on the one-step scale {c['mase']:.3g}, "
                       f"10-90 coverage {c['coverage']:.0%}, {c['origins']} origins" for c in centre.get("candidates", [])],
            "mase_scale": ("mean absolute one-step change before the first origin"
                           + (", relative to the level" if centre.get("relative") else "")
                           + "; not the scale of backtest_series, whose MASE uses the change over its season"),
            "combination": f"WIS {cb.get('wis', float('nan')):.4g}, coverage {cb.get('coverage', float('nan')):.0%}; against "
                           f"equal weights {cb.get('vs_equal_wis_pct')}%, against the best candidate so far "
                           f"{cb.get('vs_best_so_far_wis_pct')}%, against the best single in hindsight "
                           f"{cb.get('vs_best_single_wis_pct')}% ({cb.get('best_single')})",
            "gains": {k: cb.get(k) for k in ("vs_equal_wis_pct", "vs_best_so_far_wis_pct", "vs_best_single_wis_pct",
                                              "best_single")},
            "origins": f"{centre.get('origins')} from {centre.get('first_origin')}", "band": centre.get("band"),
            "significance": {k: {"vs": v.get("name", k), "significant": v.get("significant"),
                                 "p_dm": (v.get("dm") or {}).get("p_cand_better"),
                                 "p_independent": (v.get("independent") or {}).get("p_cand_better"),
                                 "independent_windows": (v.get("independent") or {}).get("n")}
                             for k, v in (centre.get("significance") or {}).items()},
            "members_final_median": centre.get("members_final"), "notes": centre.get("notes"),
            "state": "state the weights and the scores beside the forecast, and the band's calibration on the backtest "
                     "(the share of outcomes below the 10th and above the 90th percentile, and any widening), the coverage by "
                     "risk regime and today's regime, and whether the gain over each comparator is significant (both tests "
                     "below 0.05) or not; a candidate with little weight still bounds the scenarios"}
        loc = centre.get("location") or {}
        if loc.get("adopted"):
            # Live, 30 December 2026 (gold): the answer presented the weighted members as producing a centre they were
            # about 300 USD below, because only forecast.centre.location said the centre had been moved.
            unit = (lambda v: f"{100 * v:+.1f}%") if (centre.get("shrinkage") or {}).get("relative", True) else "{:+.3g}".format
            out["combination"]["centre_shift"] = (
                "after weighting, the centre and range were moved by the median past error, by horizon third: "
                f"{', '.join(unit(v) for v in loc.get('shift_by_third') or [])}. The weights and member medians alone do not "
                "reproduce the delivered centre")
    if "blend_check" in result["forecast"]:       # the blend was asked for: say whether its own backtest adopted it, and why
        out["blend_check"] = result["forecast"]["blend_check"]
    if result["forecast"].get("tilt_check"):      # the centre was flat: what trend rules were tried, and whether one was delivered
        tc = result["forecast"]["tilt_check"]
        out["tilt_check"] = {"adopt": tc.get("adopt"), "rule": tc.get("rule"), "reason": tc.get("reason"),
                             "tried": {k: v.get("result") for k, v in (tc.get("tried") or {}).items()}}
    if isinstance(result["forecast"].get("centre"), dict):
        # The centre the pack draws. The gate reads it to judge baseline_compared; _compact drops it. The blend's evidence is
        # the backtest behind the choice and is left out of the observation to keep it short.
        out["forecast"]["centre"] = {k: v for k, v in result["forecast"]["centre"].items()
                                     if k not in ("evidence", "candidates", "members_final", "weights", "method")}
    return out


def _total(fc: dict) -> float | None:
    """The sum of the centre line over the horizon (live retail: an answer quoted the 14-day total, which no tool printed).
    It is the total of the line, not a quantile of the total: the band's edges do not add up across days."""
    try:
        return round(float(sum(float(v) for v in fc["point"])), 2)
    except (KeyError, TypeError, ValueError):
        return None


BAND_FLOOR_SHARE = 0.25     # a lower quantile under this share of the centre means the additive band is too wide for a positive series


def _positive_band(fc: dict, values: list[float], args: dict | None = None) -> dict:
    """For a strictly positive history (a price, a rate), a lower quantile that falls to a small share of the centre line is
    rebuilt in logarithms: each lower quantile is the centre squared over the matching upper quantile, so the band is symmetric
    in ratio and stays above zero. The upper quantiles are not changed.

    Motivation vs Logic
    Motivation (owner review of round 14 charts, 2026-11-27): the NVDA band reached zero from the 29th day, a flat floor under
    a price that has not been near it. An additive width on a price is not a range anyone can use.
    Logic: only when min(history) > 0 and some step's 10 percent quantile is under BAND_FLOOR_SHARE of its centre. Recorded
    in ``band_shape`` so the observation and the pack's note say what was changed.
    Not for a mean-reverting rate (a policy rate, an unemployment rate), whose moves are additive, not ratios. Audit of
    round 20261129-051952 (AURATE, verified): the mirror lifted the cash rate's 60-month lower edge from below 1.4 to 3.17
    per cent. Measured (2026-11-29, RBA F1.1, real staging data, the rule combination at 66 past origins, 60 months ahead):
    with the mirror 32 per cent of outcomes fell under the 10 per cent edge and the band held 50 per cent; floored at zero
    without it, 16 and 66 per cent, and the interval score was 4.5 per cent lower. Such a band is only floored at zero.
    """
    import numpy as np
    from prophet_agent.forecast.candidates import MEAN_REVERTING
    from prophet_agent.research import driver_families as dfam
    if not values or min(values) <= 0:
        return fc
    goal = str((args or {}).get("goal") or (args or {}).get("title") or "")
    if goal and dfam.detect(goal) in MEAN_REVERTING:
        return fc
    point = np.asarray(fc["point"], dtype=float)
    q = fc["quantiles"]
    if not (point > 0).all() or not (np.asarray(q["0.1"], dtype=float) < BAND_FLOOR_SHARE * point).any():
        return fc
    out = dict(q)
    for lvl in ("0.1", "0.2", "0.3", "0.4"):
        mirror = f"{round(1 - float(lvl), 1):.1f}"
        if mirror in q:
            upper = np.maximum(np.asarray(q[mirror], dtype=float), point)
            out[lvl] = [round(float(v), 4) for v in point * point / upper]
    return {**fc, "quantiles": out, "band_shape": {"log_symmetric": True,
            "reason": "the additive lower band fell to under a quarter of the centre line on a series that stays positive"}}


def _floor_at_zero(fc: dict, values: list[float]) -> dict:
    """For a series whose history is never negative (sales, counts, prices), a forecast day below zero is not a forecast:
    the point and the band are floored at zero, and the forecast records what was floored. Otherwise the forecast is unchanged.

    Motivation vs Logic
    Motivation (audit A7-03): a 14-day total with a day at minus 3,606 was the headline of a series that cannot go below zero.
    Logic: only when the history has no negative value and the forecast does. The floor is recorded (``floor``) so the
    observation and the pack's note say what was changed, and the headline total is withheld (see _headline).
    """
    if not values or min(values) < 0:
        return fc                       # a series that goes negative in its history (net sales, returns) keeps its forecast
    raw = [float(v) for v in fc["point"]]
    if min([*raw, *(float(v) for vs in fc["quantiles"].values() for v in vs)]) >= 0:
        return fc
    days = sum(1 for v in raw if v < 0)
    # "applied" means a centre day was below zero, which is what withholds the total. A band that dips below zero is floored
    # too (it cannot be below zero for this series), but on its own it does not change the total.
    floor = {"applied": days > 0, "days_below_zero": days, "raw_min_point": round(min(raw), 3)}
    return {**fc, "point": [max(0.0, v) for v in raw],
            "quantiles": {k: [max(0.0, float(v)) for v in vs] for k, vs in fc["quantiles"].items()}, "floor": floor}


def _floor_note(fc: dict) -> str:
    """The pack's note for a floored forecast, in words a reader can check against the file."""
    shape = (" The lower range is symmetric in ratio with the upper (the additive range would have reached zero)."
             if (fc.get("band_shape") or {}).get("log_symmetric") else "")
    f = fc.get("floor") or {}
    if shape and not f.get("applied"):
        return shape
    if not f.get("applied"):
        return ""
    return (f" Forecast days below zero: {f['days_below_zero']} (lowest raw day {f['raw_min_point']:,}). The history never goes "
            "below zero, so these days are floored at zero in the chart, the workbook and the table.")


def _is_level(args: dict, title: str) -> bool:
    """True when the measure is a level (a rate, a price), read from the title or the goal's domain. Round 20261129-163137
    (AURATE): the title was the series code FIRMMCRT, so the cash rate was given a "centre line total" of 305.66 over 60
    months and an 80 per cent range for that total, which the answer then had to be argued out of."""
    return is_level_name(title) or _level_domain(str(args.get("goal") or ""))


def _health_of_delivered(fc: dict, centre: str) -> dict:
    """The health verdict re-read for the line actually delivered. TimesFM's own median is judged by ``assess``; when another
    centre (the combination, a rule) replaces it and that line rises or falls visibly against its band, a flat_expected
    verdict no longer describes the forecast. Round 20261129-163137 (AURATE): the combination rose from 4.68 to 5.47 while
    the report said "a flat median is the honest forecast"; the composer concluded the centre had to be the repeat-last rule
    and typed a table of 4.60 beside TimesFM's band, a forecast no tool made. The verdict becomes ok, and the TimesFM verdict
    is kept under timesfm_verdict."""
    from prophet_agent.forecast.direction import is_flat
    health = fc.get("health") or {}
    if centre == "timesfm" or health.get("verdict") != "flat_expected":
        return fc
    q = fc.get("quantiles") or {}
    point = fc.get("point") or []
    if len(point) < 2 or "0.1" not in q or "0.9" not in q or is_flat(point, q["0.1"], q["0.9"]):
        return fc
    first, last = float(point[0]), float(point[-1])
    way = "rises" if last > first else "falls"
    return {**fc, "health": {**health, "verdict": "ok", "timesfm_verdict": "flat_expected", "causes": [
        f"the delivered centre ({centre}) {way} from {first:.4g} to {last:.4g}; TimesFM's own median was flat, which is "
        "why its verdict was flat_expected. The line drawn is the delivered centre, not a level"]}}


# flat_expected is a valid verdict: the history has no repeating pattern, so the level line and its range are the forecast.
HEADLINE_VERDICTS = ("ok", "flat_expected")


def _headline(fc: dict) -> dict:
    """The one total an answer may headline, with the health verdict beside it (audit A7-03).

    Motivation vs Logic
    Motivation: the headline total was shown next to a health verdict of flat_unexpected and a day below zero, and the answer
    text called the verdict ok. The total must not stand alone when the check that judges the forecast did not pass.
    Logic: the total is shown only when the health verdict is ok or flat_expected and no day had to be floored. Otherwise it is withheld and
    ``withheld`` says why, in words, so the answer can show the reason first. The verdict is always reported.
    """
    verdict = (fc.get("health") or {}).get("verdict")
    reasons = []
    if fc.get("level"):
        # A level (PM2.5, a price, a rate) has no total over days: the sum of its daily values is not a figure anyone reports.
        # Live Beijing 3581d07d and d861b74e (2026-11-23): the per-station "14-day total" was still emitted after the panel total
        # was withheld. The average over the horizon and each day's own values are what the pack gives.
        reasons.append("the measure is a level (a price, rate or concentration), so its total over the horizon means nothing; "
                       "give the average over the horizon and each day's own values instead")
    if (fc.get("floor") or {}).get("applied"):
        reasons.append(f"{fc['floor']['days_below_zero']} forecast day(s) were below zero in a series whose history never is, "
                       "so they are floored at zero and the total is not a headline")
    if verdict not in HEADLINE_VERDICTS:
        reasons.append(f"the health check verdict is {verdict or 'missing'}, not ok")
    return {"verdict": verdict, "total": None if reasons else _total(fc), "withheld": "; ".join(reasons) or None}


Z90 = 1.2815515655446004          # the 90th percentile of a standard normal: the 10-90 band is +-Z90 standard deviations


def total_range(fc: dict) -> dict | None:
    """An 80 percent range for the TOTAL over the horizon, which is not the sum of the days' band edges.

    Live retail: the planner added the per-day q10 and q90 into "329,049 to 851,044" and called it the range of the 14-day total.
    That is only right if every day misses in the same direction by the same amount, so it overstates. Two bounds are given:
    ``if_days_miss_independently`` (the days' standard deviations, read from each band, add in quadrature) and
    ``if_days_miss_together`` (the edges add: the widest the total could be). The range under two assumptions lies between them; the answer states both
    and never one of them as exact. Normal approximation, centred on the centre line's total.
    """
    if fc.get("level"):
        return None                       # a level has no range for a total (see _headline)
    try:
        point, lo, hi = fc["point"], fc["quantiles"]["0.1"], fc["quantiles"]["0.9"]
        centre = sum(float(v) for v in point)
        sd = [(float(h) - float(l)) / (2 * Z90) for l, h in zip(lo, hi)]
        spread = Z90 * sum(v * v for v in sd) ** 0.5
        n = len(point)
        # The average over the horizon is the total over the step count, and so is its range: an average's range is not the
        # mean of the daily ranges (live wti_budget averaged the daily bounds by hand, and the figure could not be grounded).
        return {"centre": round(centre, 2), "steps": n, "mean_per_step": round(centre / n, 2),
                "if_days_miss_independently": {"q10": round(centre - spread, 2), "q90": round(centre + spread, 2),
                                               "mean_q10": round((centre - spread) / n, 2), "mean_q90": round((centre + spread) / n, 2)},
                "if_days_miss_together": {"q10": round(sum(float(v) for v in lo), 2), "q90": round(sum(float(v) for v in hi), 2),
                                          "mean_q10": round(sum(float(v) for v in lo) / n, 2),
                                          "mean_q90": round(sum(float(v) for v in hi) / n, 2)},
                "note": "the 80 percent range of the total, under two assumptions (days move together; days move independently), lies between these two bounds; the edges of different days do not simply add"}
    except (KeyError, TypeError, ValueError):
        return None


def range_vs_centre(fc: dict) -> dict | None:
    """How far the 10-90 percent band reaches below and above the centre line on the first and last step, in percent of the
    centre. Answers quote these ("day 30: +3.2% / -3.5%"); live, the grounding check flagged them because no tool had
    printed them."""
    try:
        point, lo, hi = fc["point"], fc["quantiles"]["0.1"], fc["quantiles"]["0.9"]
        out = {}
        for name, i in (("first_step", 0), ("last_step", len(point) - 1)):
            c = float(point[i])
            if c == 0:
                return None
            out[name] = {"below_pct": round((float(lo[i]) - c) / abs(c) * 100, 1),
                         "above_pct": round((float(hi[i]) - c) / abs(c) * 100, 1)}
        return out
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def forecast_report_tool() -> Tool:
    return Tool("forecast_report", _run, idempotent=True, observe=observe)


FORECAST_REPORT_SPEC = {
    "name": "forecast_report",
    "title": "Forecast pack",
    "activity": "Building the chart, workbook and report",
    "description": "Forecast with TimesFM 3 and produce the deliverables a person opens: a chart (PNG, SVG), a spreadsheet "
                   "(XLSX), a report (DOCX) and a PDF, listed in a sha256 manifest. It takes ONE series, or a panel of up to 50 "
                   "named series (source pointing at a multi-series file, such as one saved with pl.save_panel) in one call: the "
                   "panel gets one chart grid (12 series per figure), a workbook with a summary row per series, a report and a PDF. "
                   "Use it for the final forecast the person asked for, after any checking is done. It takes the same control "
                   "arguments as timesfm_forecast for one series; a panel uses the defaults. Pass exactly the configuration that won "
                   "your backtest, or the pack will show the default forecast. n_origins belongs to backtest_series and is refused "
                   "here; season is used only by the seasonal centre rules and the blend's rule.",
    "args": {"values": VALUES_HELP, "source": SOURCE_HELP, "horizon": "integer, 1 to 512", "title": "short title for the chart and report",
             "goal": "optional, the forecast asked for in words; with centre 'combination' it names the domain and place, "
                     "which choose the market and structural candidates",
             "centre": "optional 'combination' (every candidate - TimesFM, the simple rules and the domain's market and structural models - scored on the same rolling origins, and the line and band drawn from their backtest-weighted combination; pass goal), 'timesfm' (default) or the simple rule backtest_series named as best_baseline ('naive', 'drift', 'seasonal_naive', 'mean_last_season'): when the backtest says the rule was more accurate, chart it as the centre line with TimesFM's band around it. 'blend' is an equal-weight average of TimesFM's centre and the best of those rules; this tool backtests it on the same windows and draws it only when it beats both, otherwise the centre stays TimesFM's and blend_check says why (one series only, not a panel). For a panel, one rule for every series, or a dict {series name: rule} to set it per series (others keep timesfm); 'global_gbm' or 'global_blend' (panel only, the whole panel) sets the pooled gradient-boosted model, or its blend with TimesFM, as the centre ('blend' on a panel means global_blend)",
             "season": "optional integer: the season backtest_series used, for the seasonal centre rules and so that a tilt toward the usual level keeps the seasonal pattern (default: chosen from the data by the same rule as the backtest)",
             "tilt": "optional boolean, default true: a flat centre line is replaced by a trend, momentum or mean-reversion rule from the series' own history when that rule moves visibly and scores about as well on past windows. The result's tilt_check says what was tried. It is a choice of line, not a proven gain and not a prediction from news. Pass false when the person asked for a level",
             "calibrate": "optional true, one series only (refused for a panel): replace the 10-90 percent band by the calibrated one when a held-out test on past windows shows it covers closer to 80 percent (the point forecast never changes)",
             **CONTROL_HELP},
}
