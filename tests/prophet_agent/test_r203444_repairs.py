"""Repairs from the audit of panel round 20261129-203444, the first round on the round 185831 repairs.

Every series, table, season, page and file here is synthetic and built in the test; no figure is an observed result.
"""
import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from prophet_agent.forecast.sports import Match
from prophet_agent.runtime import contracts, goal, grounding
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.tools import sports_tool

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "prophet_agent" / "sandbox"))
import prophet_scan  # noqa: E402  (the sandbox module, imported as the sandbox does)


def _named(checks, name):
    return next((c for c in checks if c["name"] == name), None)


def _pack(weights=None, cal=True, last=4.865):
    """A synthetic single-series combination pack, as forecast_report returns it."""
    comb = {"weights": weights or {"drift": 0.12, "mean_reversion": 0.13, "naive": 0.13, "timesfm": 0.14,
                                   "vacancy_model": 0.137},
            "scores": ["naive (rule): WIS 0.6, MASE on the one-step scale 4.56, 10-90 coverage 65%, 94 origins"]}
    if cal:
        comb["band"] = {"coverage_scored": 0.7101, "widened": False,
                        "calibration": {"points": 2256, "below_p10": 0.202, "above_p90": 0.096,
                                        "reading": "about right in width"}}
    fc = {"point": [4.8, 4.82, 4.86], "quantiles": {"0.1": [4.45, 4.2, 2.87], "0.5": [4.8, 4.82, 4.86],
                                                    "0.9": [5.04, 5.3, 5.94]},
          "future_dates": ["2026-11-01", "2026-12-01", "2027-01-01"], "last_observed": {"date": "2026-10-01", "value": last},
          "health": {"verdict": "flat_expected"}}
    return {"kind": "tool", "tool": "forecast_report", "args": {"centre": "combination"},
            "result": {"ok": True, "combination": comb}, "full": {"forecast": fc}}


# ---------------------------------------------------------------- A: compound growth is not a unit change


def _scan(values, start="1871-01-01", freq="MS"):
    df = pd.DataFrame({"date": pd.date_range(start, periods=len(values), freq=freq), "value": values})
    return next((f for f in prophet_scan.scan(df, "date", "value")["findings"] if f["id"] == "changepoints.level_shift"),
                None)


def test_a_a_century_of_growth_is_not_four_unit_changes():
    """SPX from 1871: whole-segment medians made each break 126 to 341 times; the answer called them splice errors."""
    rng = np.random.default_rng(1)
    grow = 5 * np.exp(np.cumsum(0.004 + 0.04 * rng.standard_normal(1871)))
    f = _scan(grow)
    assert f is not None and f["severity"] != "blocker"
    assert all(b["median_ratio"] < 10 for b in f["evidence"]["breaks"])
    # A real change of units is still a blocker.
    unit = np.r_[np.full(200, 10.0), np.full(200, 1000.0)] + rng.standard_normal(400)
    assert _scan(unit, "1990-01-01")["severity"] == "blocker"


def test_a_a_monthly_break_is_on_a_boundary_only_in_january():
    assert prophet_scan._on_calendar_boundary("1996-11-01", 30.0) is False
    assert prophet_scan._on_calendar_boundary("1997-01-01", 31.0) is True
    assert prophet_scan._on_calendar_boundary("1997-01-01", 91.0) is False
    assert prophet_scan._on_calendar_boundary("2024-03-01", 1.0) is True


# ---------------------------------------------------------------- B: the combination is a blend and a scored trend


def test_b_a_backtest_weighted_combination_counts_as_blend_and_trend():
    """AUUNEMP: drift 0.12 and mean reversion 0.13 were weighed on 94 origins; the check counted no trend and no blend."""
    tried = pq.strategies_tried([_pack()])
    assert "blend" in tried and "trend" in tried
    bt = {"kind": "tool", "tool": "backtest_series", "args": {}, "result": {"models": {"drift": {"mase": 1.2}}}}
    assert "trend" in pq.strategies_tried([bt])
    two = _pack(weights={"naive": 0.5, "timesfm": 0.5})
    assert "blend" not in pq.strategies_tried([two]) and "trend" not in pq.strategies_tried([two])


# ---------------------------------------------------------------- C: stated figures are written from stored results


def test_c_the_stated_checks_pass_on_the_sentences_written_for_them():
    risk = {"kind": "tool", "tool": "risk_regime", "args": {},
            "result": {"today": {"label": "economic policy uncertainty, Australia", "value": 211.58, "month": "2026-10",
                                 "percentile_10y": 0.85, "regime": "high"}}}
    hist = [_pack(), risk]
    text = "Unemployment is forecast to stay near 4.8%.\n\n## Outside context\n- A page said so."
    names = {"combination_stated", "calibration_stated", "risk_stated"}
    for n in names:
        assert _named(pq.prediction_checks(hist, "", text), n)["ok"] is False
    fixed = goal._mechanical_fixes(text, hist, [{"name": n} for n in names])
    for n in names:
        assert _named(pq.prediction_checks(hist, "", fixed), n)["ok"] is True, n
    assert fixed.index("vacancy_model") < fixed.index("## Outside context")
    assert names <= goal.MECHANICAL_FIXES


# ---------------------------------------------------------------- D: a scenario that cites a step traces to that call


def _scenario(evidence, source="judgement", p=0.25):
    return {"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": [
        {"name": "Fed cuts at January 2027 meeting", "evidence": evidence, "probability": p,
         "probability_source": source, "shift_pct": 8}]},
        "result": {"ok": True}}


def test_d_a_step_citation_traces_and_a_market_probability_needs_its_figure():
    """SPX: "web_research step 2" never traced; "market_benchmark step 1" priced no rate cut at all."""
    vix = {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "vix"}, "result": {"implied_vol_pct": 23.8}}
    web = {"kind": "tool", "tool": "web_research", "args": {"queries": ["tariffs"]}, "result": {"sources": [{"t": "x"}]}}
    hist = [vix, web, _scenario("web_research step 2")]
    assert _named([pq.check_scenarios_traced("a judgement", hist)], "scenarios_traced")["ok"] is True
    assert pq.check_scenarios_traced("a judgement", [vix, web, _scenario("web_research step 1")])["ok"] is False
    market = [vix, web, _scenario("market_benchmark step 1", "market", 0.4)]
    assert pq.check_market_probability(market)["ok"] is False
    priced = {"kind": "tool", "tool": "web_fetch", "args": {},
              "result": {"text": "Fed cuts at the January 2027 meeting: 40% priced."}}
    assert pq.check_market_probability([priced, _scenario("web_fetch step 1", "market", 0.4)])["ok"] is True


# ---------------------------------------------------------------- E: the official series is not a paste of a download


def test_e_an_official_series_shorter_than_another_download_is_not_a_paste():
    """VNUNEMP: 27 official quarters, and 56 ILOSTAT quarters of another measure downloaded beside them."""
    dl = {"kind": "tool", "tool": "download_open_data", "args": {}, "result": {"row_count": 56, "sandbox_file": "in/x.csv"}}
    fc = {"kind": "tool", "tool": "timesfm_forecast", "args": {},
          "result": {"config": {"history_points": 27}, "point": [1.0]}}
    assert contracts._series_shorter_than_file([dl, fc]) is not None
    off = {"kind": "tool", "tool": "official_series", "args": {}, "result": {"points": 27}}
    assert contracts._series_shorter_than_file([off, dl, fc]) is None


# ---------------------------------------------------------------- F: the pack's facts are pinned beside the evidence


def test_f_the_pinned_facts_hold_the_weights_and_the_last_observation():
    """GOLD: after compaction the evaluator said the pack held no weights, and the answer gave a wrong latest price."""
    facts = pq.pack_facts([_pack(last=4105.0)])
    assert "last observation: 2026-10-01 = 4105.0" in facts and "timesfm 0.1400" in facts
    assert "delivered range: first step 2026-11-01" in facts and "10-90 coverage 71.0%" in facts
    assert goal._pack_pin([_pack()]).startswith("Stored facts of the delivered forecast")
    assert goal._pack_pin([]) == ""


# ---------------------------------------------------------------- G: the season before this one is in the history


def _csv(matches):
    lines = ["Date,HomeTeam,AwayTeam,FTHG,FTAG"]
    lines += [f"{m.date},{m.home},{m.away},{'' if m.home_goals is None else m.home_goals},"
              f"{'' if m.away_goals is None else m.away_goals}" for m in matches]
    return ("\n".join(lines) + "\n").encode()


def _round_robin(teams, year, played=True):
    out, d = [], dt.date(year, 8, 10)
    for i, h in enumerate(teams):
        for j, a in enumerate(teams):
            if i != j:
                out.append(Match(d.isoformat(), h, a, (i + j) % 3 if played else None, (i * j) % 2 if played else None))
                d += dt.timedelta(days=1)
    return out


def test_g_a_named_history_that_skips_last_season_gets_it_added():
    """EPL: history 2022/23 to 2024/25 for the 2026/27 season; 2025/26 never reached the ratings."""
    clubs = [f"Club {chr(65 + k)}" for k in range(10)]
    now = _round_robin(clubs, 2026, played=False)
    last = _round_robin(clubs[:8] + ["Old X", "Old Y"], 2025)
    older = _round_robin(clubs[:9] + ["Old Z"], 2024)
    named = _round_robin(clubs, 2023)

    def fetch(url):
        if "/E0.csv" not in url:
            raise RuntimeError("HTTP 404")
        return _csv(last if "/2526/" in url else older)
    history, info = sports_tool._complete_history(now[:20], now[20:], named, fetch)
    assert len(history) == len(last) + len(named) and info["league"] == "E0" and "2025/26" in info["note"]
    # A history that already holds last season is left as it is, and the league is still found.
    same, info2 = sports_tool._complete_history(now[:20], now[20:], last + named, fetch)
    assert len(same) == len(last) + len(named) and info2["league"] == "E0" and "note" not in info2


def test_g_the_paths_table_keeps_every_club_led_by_the_contenders(monkeypatch):
    """EPL: all 20 clubs named alphabetically, and the paths kept were Arsenal to Crystal Palace."""
    from prophet_agent.artifacts import build
    seen = {}
    monkeypatch.setattr(build, "run_python", lambda code, **kw: seen.update(kw) or None)
    paths = {f"Club {chr(65 + k)}": [{"game": 38, "median": 30 + 3 * k, "p10": 20, "p90": 40}] for k in range(12)}
    teams = [{"team": t, "current": 10, "median": 50, "p10": 40, "p90": 60} for t in paths]
    build.build_league_pack(teams=teams, title="t", paths=paths)
    import json
    sent = json.loads(seen["files"]["data/input.json"])["paths"]
    assert len(sent) == 12 and list(sent)[0] == "Club L"


# ---------------------------------------------------------------- H: the run's own date is not a finding


def test_h_a_date_on_or_after_the_run_date_is_not_an_untraced_finding():
    text = "Mid-season managerial changes after 2026-11-29 are not in the model. A level shift on 2020-03-01."
    hist = [{"kind": "tool", "tool": "x", "args": {}, "result": {"note": "nothing dated"}}]
    assert grounding.untraced_dates(text, hist, "g", "2026-11-29") == ["2020-03-01"]
    assert "2026-11-29" in grounding.untraced_dates(text, hist, "g")


# ---------------------------------------------------------------- I: the rate in force is the target in force


def test_i_a_stale_current_rate_is_replaced_by_the_target_in_force():
    """AURATE: "The RBA cash rate target is 4.35% as of the 3 November 2026 meeting"; 4.85 was in force since 4 November."""
    dl = {"kind": "tool", "tool": "download_open_data", "args": {},
          "result": {"target_in_force": "4.85 per cent, in force since 2026-11-04 (F1 daily, to 2026-11-26). A month's value"}}
    hist = [dl, _pack(last=4.83)]
    text = ("The RBA cash rate target is **4.35%** as of the 3 November 2026 meeting.\n- Current rate: 4.35% (media release)\n"
            "- Market pricing: 1m implied 4.71%, above the current target.\n- The rate held at 4.35% (Dec 2023 - Nov 2024).")
    check = pq.check_current_rate(text, hist)
    assert check["ok"] is False and check["detail"].count("(4.35%)") == 2
    fixed = goal._mechanical_fixes(text, hist, [check])
    assert "**4.85%** as of" in fixed and "Current rate: 4.85%" in fixed and "4.71%" in fixed and "at 4.35% (Dec" in fixed
    assert pq.check_current_rate(fixed, hist)["ok"] is True
    assert pq.check_current_rate("The month's average was 4.83%.", hist)["ok"] is True
    assert pq.check_current_rate(text, [_pack()]) is None


# ---------------------------------------------------------------- J: a band too short to calibrate is widened by the pooled factor


def test_j_a_raw_band_on_a_very_short_series_is_widened_about_its_median():
    """VNUNEMP: 27 quarters, no origin fits at eight steps, and the raw band was 2.17 to 2.34 (0.34 of the own-change spread)."""
    from prophet_agent.tools import report_tool as rt
    fc = {"point": [2.218] * 3, "quantiles": {"0.1": [2.19, 2.18, 2.17], "0.5": [2.218] * 3, "0.9": [2.26, 2.30, 2.34]},
          "config": {}}
    out = rt._short_series_band(fc, [2.2] * 27, {"goal": "Vietnam unemployment rate"})
    lo, hi = out["quantiles"]["0.1"][-1], out["quantiles"]["0.9"][-1]
    assert abs((hi - lo) - rt.SHORT_SERIES_WIDEN * (2.34 - 2.17)) < 1e-6 and out["quantiles"]["0.5"] == [2.218] * 3
    assert out["config"]["band_source"] == "short_series_widened" and "27 points" in out["band_widening"]["note"]
    assert rt._short_series_band(fc, [2.2] * 31, {}) is fc                          # long enough to calibrate
    assert rt._short_series_band({**fc, "config": {"band_source": "calibrated"}}, [2.2] * 27, {})["config"] == \
        {"band_source": "calibrated"}
    combo = {**fc, "centre": {"rule": "combination"}}
    assert rt._short_series_band(combo, [2.2] * 27, {}) is combo
    # A price is widened in logs, so the lower edge stays positive.
    gold = {"point": [100.0], "quantiles": {"0.1": [50.0], "0.5": [100.0], "0.9": [150.0]}, "config": {}}
    g = rt._short_series_band(gold, [100.0] * 20, {"goal": "gold price"})
    assert 0 < g["quantiles"]["0.1"][0] < 50.0 and g["quantiles"]["0.9"][0] > 150.0
