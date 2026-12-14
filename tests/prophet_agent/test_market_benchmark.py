"""market_benchmark (round 20261128-063203 audits): the market's own forecast to compare with. Offline: the files are stubs
in each source's real layout."""
from __future__ import annotations

import math

import pytest

from prophet_agent.opendata import market_benchmark as mb
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.runtime.runner import ArgumentRejected
from prophet_agent.tools.market_benchmark_tool import _run


def _f1() -> bytes:
    head = ("﻿F1 INTEREST RATES AND YIELDS - MONEY MARKET\n"
            "Title,Cash Rate Target,EOD 1-month BABs/NCDs,EOD 3-month BABs/NCDs,EOD 6-month BABs/NCDs,1-month OIS,"
            "3-month OIS,6-month OIS\n"
            "Units,Per cent,Per cent,Per cent,Per cent,Per cent,Per cent,Per cent\n"
            "Series ID,FIRMMCRTD,FIRMMBAB30D,FIRMMBAB90D,FIRMMBAB180D,FIRMMOIS1D,FIRMMOIS3D,FIRMMOIS6D\n")
    rows = []
    import datetime as dt
    day = dt.date(2015, 1, 1)
    for k in range(300):                  # an overlap where bank bills sit 0.1, 0.2 and 0.3 above OIS
        d = (day + dt.timedelta(days=k)).strftime("%d-%b-%Y")
        rows.append(f"{d},2.00,2.10,2.20,2.30,2.00,2.00,2.00")
    rows.append("03-Nov-2026,4.60,4.70,4.80,4.90,,,")
    rows.append("04-Nov-2026,4.85,4.95,5.10,5.40,,,")
    rows.append("05-Nov-2026,4.85,,,,,,")
    return (head + "\n".join(rows) + "\n").encode()


def test_the_cash_rate_path_is_the_bank_bill_curve_less_its_spread_to_ois():
    out = mb.benchmark("au_cash_rate", get=lambda url: _f1())
    assert out["target"] == {"date": "2026-11-04", "value": 4.85} and out["as_of"] == "2026-11-04"
    assert out["spread_to_ois"]["3m"]["median"] == pytest.approx(0.2)
    assert out["implied_average"] == {"1m": pytest.approx(4.85), "3m": pytest.approx(4.9), "6m": pytest.approx(5.1)}
    fwd = {p["months"]: p for p in out["implied_forwards"]}
    assert fwd["1-3"]["rate"] == pytest.approx((3 * 4.9 - 4.85) / 2) and fwd["3-6"]["vs_target_bp"] == 45
    assert out["recent_decisions"][-1] == {"date": "2026-11-04", "from": 4.6, "to": 4.85}
    assert out["source_url"].startswith("https://www.rba.gov.au/") and "estimate" in out["method"]


def test_the_options_range_reverts_toward_the_long_run_volatility():
    body = "DATE,OPEN,HIGH,LOW,CLOSE\n" + "\n".join(f"01/{d:02d}/2025,0,0,0,{15 + (d % 3)}" for d in range(1, 29)) + \
        "\n11/26/2026,0,0,0,30.0\n"
    out = mb.benchmark("vix", level=6000, months=[1, 24], get=lambda url: body.encode())
    assert out["implied_vol_pct"] == 30.0 and out["as_of"] == "2026-11-26" and out["long_run_median_pct"] == 16.0
    one, two_years = out["implied_range"]
    assert 16.0 < two_years["vol_pct"] < one["vol_pct"] < 30.0, "high volatility today fades toward the long-run level"
    assert two_years["q10"] < 6000 < two_years["q90"]
    assert two_years["width_log"] == pytest.approx(2 * mb.Z90 * two_years["vol_pct"] / 100 * math.sqrt(2), rel=1e-3)
    gvz = mb.benchmark("gvz", level=4000, get=lambda url: b"observation_date,GVZCLS\n2026-11-24,33.6\n2026-11-25,.\n")
    assert gvz["implied_vol_pct"] == 33.6 and gvz["as_of"] == "2026-11-24", "FRED's '.' is a missing day"


def test_the_tool_refuses_what_it_cannot_answer():
    with pytest.raises(ArgumentRejected, match="kind must be"):
        _run({"kind": "bitcoin"}, "k")
    with pytest.raises(ArgumentRejected, match="level is required"):
        _run({"kind": "vix"}, "k")
    with pytest.raises(ArgumentRejected, match="months"):
        _run({"kind": "gvz", "level": 1, "months": [0]}, "k")
    with pytest.raises(ArgumentRejected, match="unknown arguments"):
        _run({"kind": "vix", "level": 1, "symbol": "x"}, "k")


def _spx_pack(lo, hi):
    return {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True, "files": ["out/f.png"]},
            "full": {"forecast": {"point": [7000.0] * 24, "quantiles": {"0.1": [lo] * 24, "0.9": [hi] * 24},
                                  "last_observed": {"date": "2026-11-24", "value": 7200.0},
                                  "future_dates": ["2028-11-30"]}}}


def _vix(vol=26.6, long_run=18.0):
    return {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "vix", "level": 7200},
            "result": {"ok": True, "kind": "vix", "implied_vol_pct": vol, "long_run_median_pct": long_run,
                       "as_of": "2026-11-26", "source_url": mb.SOURCES["vix"]}}


def test_a_band_far_narrower_than_the_options_market_blocks():
    # Live SPX (round 20261128-063203): 7170 to 9135 at 24 months beside a VIX of 26.6.
    c = pq.check_market_band([_vix(), _spx_pack(7170, 9135)])
    assert not c["ok"] and c["severity"] == "block" and "VIX 26.6" in c["detail"]
    wide = pq.check_market_band([_vix(), _spx_pack(4900, 10200)])
    assert wide["ok"]
    assert pq.check_market_band([_spx_pack(7170, 9135)]) is None, "no market reading, no check"


def test_the_answer_states_the_market_forecast_it_read():
    path = {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "au_cash_rate"},
            "result": {"ok": True, "kind": "au_cash_rate", "implied_average": {"1m": 4.705, "3m": 4.72, "6m": 4.87},
                       "implied_forwards": [{"months": "3-6", "rate": 5.02}], "source_url": mb.SOURCES["au_cash_rate"],
                       "as_of": "2026-11-26"}}
    silent = pq.check_market_stated("The centre rises to 5.44% by 2031.", [path])
    assert not silent["ok"] and silent["severity"] == "block"
    said = pq.check_market_stated("Bank bills imply an average cash rate of 4.72% over three months.", [path])
    assert said["ok"]
    assert pq.check_market_stated("VIX is 26.6, implying a wide range.", [_vix()])["ok"]
    assert pq.check_market_stated("anything", []) is None


def test_each_meeting_the_curve_reaches_gets_its_implied_move_and_noise_is_not_read_as_a_move():
    """Audit 2026-12-09 B4 stage 2: the market-implied move by each scheduled RBA decision, from the bank bill forwards. A move
    inside the bank bill spread's own error gets no direction (live 2026-12-11: -11 bp then +20 bp, both inside it)."""
    from prophet_agent.opendata.market_benchmark import meeting_moves
    spreads = {"1m": {"p10": -0.03, "p90": 0.27}, "3m": {"p10": -0.01, "p90": 0.41}, "6m": {"p10": 0.04, "p90": 0.56}}
    path = {"as_of": "2026-12-10", "target": {"date": "2026-12-09", "value": 4.85}, "spread_to_ois": spreads,
            "implied_forwards": [{"months": "0-1", "rate": 4.85}, {"months": "1-3", "rate": 4.7425},
                                 {"months": "3-6", "rate": 5.05}]}
    rows = meeting_moves(path, ["2026-12-08", "2027-02-09", "2027-03-23", "2027-05-04", "2027-06-22", "2027-08-10"])
    assert [r["meeting"] for r in rows] == ["2027-02-09", "2027-03-23", "2027-05-04"]   # past and beyond six months dropped
    feb, mar, _ = rows
    assert feb["error_bp"] == 39.0 and feb["direction"] == "unclear" and "implied_probability_of_a_move" not in feb
    assert mar["error_bp"] == 73.0 and mar["direction"] == "unclear"
    priced = meeting_moves({**path, "implied_forwards": [{"months": "0-1", "rate": 4.85}, {"months": "1-3", "rate": 4.30},
                                                          {"months": "3-6", "rate": 4.30}]}, ["2027-02-09"])
    assert priced[0]["direction"] == "cut" and priced[0]["implied_25bp_moves"] == 2.2
    bare = meeting_moves({k: v for k, v in path.items() if k != "spread_to_ois"}, ["2027-02-09"])
    assert bare[0]["direction"] == "cut" and bare[0]["implied_probability_of_a_move"] == 0.43   # no spread record: as computed


def test_the_calendar_supplies_the_official_rba_decisions_after_the_curve_date():
    from prophet_agent.opendata.market_benchmark import _cash_rate_meetings
    days = _cash_rate_meetings("2026-12-10")
    assert days[:2] == ["2027-02-09", "2027-03-23"] and all(d > "2026-12-10" for d in days)


def test_tidy_drops_the_table_row_that_stated_the_vix_and_the_final_guard_restores_the_figure():
    """Round 20261214-172927 (SPX): the answer stated the VIX implied volatility only in a driver-table row. tidy_driver_tables
    drops a row whose effect is "no effect", so it removed the figure after the checks had passed, and market_stated then failed
    on the text the mission delivered. The final guard in goal_program re-checks the returned text and restores the sentence."""
    from prophet_agent.runtime import driver_quality

    vix = {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "vix"}, "result": {
        "ok": True, "kind": "vix", "as_of": "2026-12-11", "implied_vol_pct": 23.25, "long_run_median_pct": 17.58, "level": 7390.2,
        "what": "CBOE Volatility Index", "source_url": mb.SOURCES["vix"],
        "implied_range": [{"months": 12, "q10": 6129.1, "q90": 8910.8}, {"months": 24, "q10": 5275.5, "q90": 10352.5}]}}
    point = [7400.0 + k for k in range(24)]
    pack = {"kind": "tool", "tool": "forecast_report", "args": {"goal": "Forecast the index month by month over the next 2 years."},
            "result": {"ok": True}, "full": {"forecast": {"point": point, "quantiles": {"0.1": [p * 0.9 for p in point],
                                                                                       "0.5": point, "0.9": [p * 1.1 for p in point]},
                                                          "last_observed": {"value": 7390.2}}}}
    hist = [vix, pack]
    draft = (
        "The S&P 500 is forecast to reach 9,761 by November 2028.\n\n"
        "| Driver | Channel | Figure | Mechanism | Test |\n"
        "|---|---|---|---|---|\n"
        "| Volatility & flows (VIX) | Social | 23.25% (above long-run 17.58%) | Higher vol lowers prices | Tested, no effect on centre (gated) |\n"
    )
    assert pq.check_market_stated(draft, hist)["ok"]

    tidied = driver_quality.tidy_driver_tables(draft)
    assert "23.25" not in tidied
    assert pq.check_market_stated(tidied, hist)["ok"] is False

    restored = pq.add_market_sentence(tidied, hist)
    assert restored != tidied
    assert pq.check_market_stated(restored, hist)["ok"]
    assert "23.25" in restored
