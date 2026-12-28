"""Repairs from the audit of panel round 20261129-111603 (and the AURATE band read in round 20261129-051952).

Every series here is synthetic unless a test says otherwise; no figure is an observed result.
"""
import datetime as dt
import json

import pytest

from prophet_agent.opendata import catalogue
from prophet_agent.tools import series_io
from prophet_agent.tools.report_tool import _positive_band


def _months(n, start=dt.date(2000, 1, 31)):
    out, y, m = [], start.year, start.month
    for _ in range(n):
        nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
        out.append((nxt - dt.timedelta(days=1)).isoformat())
        y, m = nxt.year, nxt.month
    return out


def test_decision_dates_are_irregular_and_regular_calendars_are_not():
    """Round 20261129-111603 (AURATE): 97 RBA decision dates were saved as a monthly series and forecast 55 steps ahead."""
    decisions = ["1990-01-23", "1990-02-15", "1990-04-04", "1990-08-02", "1990-10-15", "1990-12-18", "1991-04-04",
                 "1991-05-16", "1991-09-03", "1991-11-06", "1992-01-08", "1992-03-25", "1992-07-08", "1993-03-23",
                 "1994-08-17", "1994-10-24"]
    assert "gaps" in series_io.irregular_dates(decisions)
    assert series_io.irregular_dates(_months(120)) is None
    trading = [d.isoformat() for d in (dt.date(2024, 1, 1) + dt.timedelta(days=k) for k in range(400)) if d.weekday() < 5]
    assert series_io.irregular_dates(trading) is None
    quarters = [f"{2000 + k // 4}-{3 * (k % 4) + 3:02d}-28" for k in range(40)]
    assert series_io.irregular_dates(quarters) is None
    gappy = _months(60)
    del gappy[10], gappy[30]                                        # two missing months do not make a monthly series irregular
    assert series_io.irregular_dates(gappy) is None
    assert series_io.irregular_dates(["2020-01-01"] * 3) is None    # too few, or not increasing: not judged here


def test_a_saved_series_on_irregular_dates_is_refused_with_the_fix(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    rid = "b" * 32
    out = tmp_path / rid / "out"
    out.mkdir(parents=True)
    dates = ["1990-01-31", "1990-02-28", "1990-04-30", "1990-08-31", "1990-10-31", "1990-12-31", "1991-04-30",
             "1991-05-31", "1991-09-30", "1991-11-30", "1992-01-31", "1992-03-31", "1992-07-31", "1993-03-31"]
    doc = {"series": {"rate": [17.0 - 0.5 * k for k in range(len(dates))]}, "dates": dates,
           "provenance": {"origin": "synthetic"}}
    (out / "series.json").write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="not evenly spaced.*carry each value forward"):
        series_io.resolve_series({"source": {"run_id": rid, "file": "out/series.json"}})
    doc["dates"] = _months(len(dates))
    (out / "series.json").write_text(json.dumps(doc))
    assert series_io.resolve_series({"source": {"run_id": rid, "file": "out/series.json"}})[0][0] == "rate"


def test_the_cash_rate_search_offers_the_monthly_history_first():
    for q in ("Australia cash rate target Reserve Bank of Australia", "Australia's official interest rate"):
        first = catalogue.direct_sources(q)[0]
        assert first["source"] == "rba_cash_rate" and first["call"]["args"]["params"]["series"] == "FIRMMCRT"
    assert [d["source"] for d in catalogue.direct_sources("RBA cash rate")] == ["rba_cash_rate", "market_benchmark"]


def _wide_rate_band(h=6):
    return {"point": [5.0] * h, "quantiles": {"0.1": [0.8] * h, "0.2": [2.0] * h, "0.3": [3.0] * h, "0.4": [4.0] * h,
                                            "0.5": [5.0] * h, "0.6": [6.0] * h, "0.7": [7.0] * h, "0.8": [8.0] * h,
                                            "0.9": [9.5] * h}}


def test_a_rate_band_is_not_mirrored_in_ratio():
    """Round 20261129-051952 (AURATE): the mirror lifted the cash rate's lower edge to 3.17; a price keeps the mirror."""
    fc = _wide_rate_band()
    hist = [4.0, 4.5, 4.85]
    assert _positive_band(fc, hist, {"goal": "Forecast the Reserve Bank of Australia cash rate over 5 years"}) is fc
    assert _positive_band(fc, hist, {"goal": "Forecast Australia's monthly unemployment rate"}) is fc
    gold = _positive_band(fc, hist, {"goal": "Forecast the gold price in US dollars"})
    assert gold["band_shape"]["log_symmetric"] and gold["quantiles"]["0.1"][0] == pytest.approx(25 / 9.5, abs=1e-3)
    assert _positive_band(fc, hist)["band_shape"]["log_symmetric"]          # no goal: unchanged behaviour


def test_a_policy_rate_spreads_its_combination_origins_over_the_history(monkeypatch):
    """Measured on the cash rate (RBA F1.1): the latest 120 origins all start near the zero bound; unemployment keeps them."""
    from prophet_agent.forecast import candidates as cd
    from prophet_agent.forecast import ensemble as en
    from prophet_agent.tools import report_tool as rt
    seen = {}
    monkeypatch.setattr(rt, "_engine", lambda: None)
    monkeypatch.setattr(rt, "run_dates", lambda args, name: None)
    monkeypatch.setattr(cd, "build", lambda *a, **k: ([], [], False))
    monkeypatch.setattr(cd, "regime_labels", lambda *a, **k: (None, "", []))

    def fake_run(values, h, cands, **kw):
        seen.update(kw)
        raise ValueError("stop here")
    monkeypatch.setattr(en, "run", fake_run)
    fc = {"point": [4.85] * 60}
    rt._combination_centre(fc, [4.0] * 435, {"goal": "Forecast the RBA cash rate target over 5 years"}, "rate")
    assert seen["step"] == 3 and seen["n_origins"] == 120                 # 315 possible origins, 120 spread 3 apart
    assert seen["regime_widen"] is False                                   # measured worse out of sample on rates
    rt._combination_centre({"point": [4.0] * 24}, [4.0] * 435, {"goal": "Forecast Australia's unemployment rate"}, "u")
    assert seen["step"] == 1


def test_the_delivered_forecast_survives_the_clip():
    """Round 20261129-111603: the forecast's last value and band sat past character 4,742 of an 11,500-character view."""
    from prophet_agent.runtime import goal
    res = {"combination": {"detail": "x" * 6000}, "window": {"first": "2026-11-01", "last": "2028-10-01", "steps": 24},
           "forecast": {"last_observed": {"date": "2026-10-01", "value": 4.865}, "point": [4.85] * 24,
                        "q10": [4.3] * 24, "q90": [5.4] * 24, "centre": {"rule": "combination", "band": {"x": 1}}},
           "headline": {"verdict": "flat_expected"}}
    obs = {"kind": "tool", "tool": "forecast_report", "args": {"horizon": 24}, "result": res}
    text = goal._clip(goal._view(obs), 7)
    assert '"value":4.865' in text and '"forecast.q90":[5.4' in text and "flat_expected" in text
    sim = {"kind": "tool", "tool": "simulate_season", "args": {"n_sims": 10000},
           "result": {"backtest": {"x": "y" * 5000}, "teams": {"rows": [["Brighton", 22, 80.4]]}}}
    assert "Brighton" in goal._clip(goal._view(sim), 8)
    assert "delivered" not in goal._view({"kind": "tool", "tool": "forecast_report", "error": "boom", "args": {}})


def test_the_combination_runs_on_the_grain_series_once_it_exists():
    """Round 20261129-111603 (SPX): two combinations ran on the daily driver file after the monthly series was built."""
    from prophet_agent.runtime import goal
    daily = {"run_id": "d" * 32, "file": "out/series.json"}
    grain_run = "e" * 32
    code = goal.GRAIN_MARK + "\nprint(1)"
    hist = [{"kind": "tool", "tool": "backtest_series", "args": {"source": daily, "horizon": 504}, "result": {}},
            {"kind": "tool", "tool": "sandbox_python", "args": {"code": code},
             "result": {"ok": True, "run_id": grain_run, "outputs": ["out/series_monthly.json (2088 bytes)"]}}]
    tools = {"forecast_report": object()}
    g = "Forecast the S&P 500 month by month over the next 2 years"
    assert goal._combination_step(g, hist, tools) is None                   # waits for a forecast of the monthly file
    monthly = {"run_id": grain_run, "file": "out/series_monthly.json"}
    hist.append({"kind": "tool", "tool": "forecast_report", "args": {"source": monthly, "horizon": 24, "centre": "drift"},
                 "result": {}})
    step = goal._combination_step(g, hist, tools)
    assert step["args"]["source"] == monthly and step["args"]["horizon"] == 24


def test_a_month_labelled_at_its_start_holds_the_whole_month():
    """Round 20261129-111603 (SPX): the 25 November close was labelled 2026-11-01 by the monthly resample."""
    from prophet_agent.runtime import contracts
    hist = [{"kind": "tool", "tool": "forecast_report", "args": {"horizon": 24},
             "result": {"forecast": {"last_observed": {"date": "2026-11-01", "value": 7182.78}}}}]
    ok = "The data are daily closes from 2016-11-28 to 2026-11-25, resampled to months."
    bad = "The data are daily closes from 2016-11-28 to 2026-12-03, resampled to months."
    names = lambda a: {c["name"] for c in contracts.check_answer(a, hist) if not c["ok"]} if hasattr(contracts, "check_answer") else set()
    assert "answer_data_end" not in names(ok)
    assert "answer_data_end" in names(bad)


def test_a_quarterly_horizon_longer_than_the_history_is_refused_with_its_span(tmp_path, monkeypatch):
    from prophet_agent.tools import report_tool as rt
    dates = [f"{2020 + k // 4}-{3 * (k % 4) + 1:02d}-01" for k in range(27)]
    monkeypatch.setattr(rt, "run_dates", lambda args, name: dates)
    note = rt._horizon_within_history({"horizon": 24, "source": {}}, [("u", [2.2] * 27)])
    assert note and "6.0 years" in note and "longest horizon" in note
    assert rt._horizon_within_history({"horizon": 8, "source": {}}, [("u", [2.2] * 27)]) is None
    monkeypatch.setattr(rt, "run_dates", lambda args, name: None)
    assert rt._horizon_within_history({"horizon": 150, "values": []}, [("s", [1.0] * 60)]) is None   # undated: not judged


def _season(clubs, start, played_rounds, rng):
    from prophet_agent.forecast.sports import Match
    pairs = [(a, b) for a in clubs for b in clubs if a != b]
    rng.shuffle(pairs)
    out = []
    for k, (a, b) in enumerate(pairs):
        day = (start + dt.timedelta(days=k // 10 * 3)).isoformat()
        done = k < played_rounds * 10
        out.append(Match(day, a, b, int(rng.integers(0, 4)) if done else None, int(rng.integers(0, 3)) if done else None))
    return out


def test_an_earlier_season_passed_as_results_fits_the_ratings_as_history():
    """Round 20261129-111603 (EPL): 2025/26 results beside 2026/27 fixtures failed on the promoted clubs."""
    import numpy as np
    from prophet_agent.forecast import sports
    rng = np.random.default_rng(4)
    old = [f"Club {c}" for c in "ABCDEFGHIJKLMNOPQRST"]
    new = old[:17] + ["Coventry", "Hull", "Ipswich"]
    last = [m for m in _season(old, dt.date(2025, 8, 15), 38, rng)]
    this = _season(new, dt.date(2026, 8, 14), 11, rng)
    out = sports.simulate_season(last, this, n_sims=200, seed=1)
    assert any("earlier season" in n for n in out["notes"])
    assert {r["team"] for r in out["teams"]} == set(new)
    with pytest.raises(ValueError, match="names do not match"):           # same dates overlapping: still a real mismatch
        same = [m for m in _season(old, dt.date(2026, 8, 14), 11, rng) if m.played]
        sports.simulate_season(same, this, n_sims=200, seed=1)


def test_a_monthly_forecast_table_must_carry_the_delivered_pack():
    """Round 20261129-111603 (GOLD): the table held a candidate's drift path moved a month later, not the delivered centre."""
    from prophet_agent.runtime import prediction_quality as pq
    pack = {"kind": "tool", "tool": "forecast_report", "args": {"horizon": 3}, "result": {"files": []},
            "full": {"forecast": {"future_dates": ["2026-11-01", "2026-12-01", "2027-01-01"],
                                  "point": [4120.7, 4150.1, 4184.9],
                                  "quantiles": {"0.1": [3911.4, 3813.4, 3756.4], "0.9": [4396.2, 4552.1, 4686.4]}}}}
    good = ("| Month | Centre | Lower (10%) | Upper (90%) |\n|---|---|---|---|\n| Nov 2026 | $4,121 | 3,911 | 4,396 |\n"
            "| Dec 2026 | $4,150 | 3,813 | 4,552 |\n| 2027-01 | 4,185 | 3,756 | 4,686 |")
    bad = ("| Month | Forecast |\n|---|---|\n| Nov 2026 | 4,105 |\n| Dec 2026 | 4,163 |\n| Jan 2027 | 4,221 |")
    assert pq.check_forecast_table(good, [pack])["ok"] is True
    out = pq.check_forecast_table(bad, [pack])
    assert out["ok"] is False and "3 of 3" in out["detail"]
    assert pq.check_forecast_table(bad, [pack, {"kind": "tool", "tool": "scenario_forecast", "args": {},
                                                "result": {"end": {"q10": 1, "q90": 2}}}]) is None
    assert pq.check_forecast_table("| Club | Pts |\n|---|---|\n| Arsenal | 30 |", [pack]) is None


def test_placeholder_rows_in_a_forecast_table_are_refused():
    """Round 20261129-125726 (AURATE, verified): 57 of 60 table rows held '...'."""
    from prophet_agent.runtime import prediction_quality as pq
    pack = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {},
            "full": {"forecast": {"future_dates": ["2026-12-31", "2027-01-31"], "point": [4.74, 4.75],
                                  "quantiles": {"0.1": [4.02, 3.77], "0.9": [5.10, 5.28]}}}}
    table = "| Date | Median | 10th percentile | 90th percentile |\n|---|---|---|---|\n| 2026-12-31 | 4.74 | 4.02 | 5.10 |\n" \
            "| 2027-01-31 | ... | ... | ... |"
    out = pq.check_forecast_table(table, [pack])
    assert out["ok"] is False and "'...'" in out["detail"]


def test_the_regime_widening_can_be_reported_without_being_applied():
    import numpy as np
    from prophet_agent.forecast import candidates as cd
    from prophet_agent.forecast import ensemble as en
    rng = np.random.default_rng(7)
    n = 300
    labels = [None] + ["high" if (t // 25) % 2 else "low" for t in range(n)]
    shocks = np.array([rng.normal(0, 3.0 if labels[t + 1] == "high" else 0.5) for t in range(n)])
    y = 50 + np.cumsum(shocks)
    labels[-1] = "high"
    cands = cd.rule_candidates(y, log=False, season=None, mean_reverting=False)
    on = en.run(y, 6, cands, n_origins=200, step=1, min_train=60, regimes=labels)
    off = en.run(y, 6, cands, n_origins=200, step=1, min_train=60, regimes=labels, regime_widen=False)
    assert on["band"]["regime"]["widened"] and not off["band"]["regime"]["widened"]
    assert off["band"]["regime"]["scales_not_applied"] == on["band"]["regime"]["scales"]
    w = lambda r: float(np.mean(np.asarray(r["forecast"]["quantiles"])[:, 8] - np.asarray(r["forecast"]["quantiles"])[:, 0]))
    assert w(off) < w(on)


def test_a_misquoted_range_is_replaced_by_the_packs_own():
    """Round 20261129-125726 (GOLD): '$3,621 to $4,653' (a one-month options range) against a pack ending 3,670 to 5,824."""
    from prophet_agent.runtime import prediction_quality as pq
    pack = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {},
            "full": {"forecast": {"quantiles": {"0.1": [3900.0, 3670.454], "0.9": [4400.0, 5824.41]}}}}
    text = ("The gold price was $4,105 in October 2026. Over the next year it has an 80% range of **$3,621 to $4,653**.\n\n"
            "Rates fell from 5.5 to 4.0 per cent.")
    out = pq.replace_band(text, [pack])
    assert "$3,670 to $5,824" in out and "5.5 to 4.0" in out and "$4,105" in out
    assert pq.check_answer_band(out, [pack])["ok"] is True
    assert pq.replace_band("A range of 3621.5 to 4653.25.", [pack]) == "A range of 3670.5 to 5824.41."
    assert pq.replace_band(text, []) == text


def test_the_answer_written_after_refused_finishes_gets_the_stored_sentences(monkeypatch):
    """Round 20261129-125726 (AUUNEMP): the level sentence was never added on this path."""
    from prophet_agent.runtime import contracts, goal
    seen = []
    monkeypatch.setattr(contracts, "finishing_sentences", lambda t, h: t + " LEVEL")
    monkeypatch.setattr(goal, "_gap_answer_claims", lambda t, h, g: seen.append(t) or [])
    text, wrong = goal._checked_gap_answer(None, None, "t", 0, "g", [], None, "", "Answer.")
    assert text == "Answer. LEVEL" and wrong == [] and seen == ["Answer. LEVEL"]
