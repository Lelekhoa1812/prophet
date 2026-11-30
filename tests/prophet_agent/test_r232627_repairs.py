"""Repairs from panel round 20261129-232627 (the laptop slept through it) and the audit of round 20261129-203444's driver maps.

Every series, page, figure and forecast here is synthetic and built in the test; no figure is an observed result.
"""
from prophet_agent.nim.schema import validate
from prophet_agent.runtime import goal, runner
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.runtime.runner import Runtime
from prophet_agent.runtime.store import Store
from prophet_agent.tools import research_tools


# ---------------------------------------------------------------- A: a sleeping machine does not spend the allowance


def test_a_the_segment_allowance_counts_working_time_not_wall_time(tmp_path, monkeypatch):
    """Round 232627: ten hours of hibernation spent every mission's thirty-minute allowance; the wall clock jumped."""
    store = Store(tmp_path / "a.sqlite")
    mid = store.create_mission("check", {"max_seconds": 1800})
    seen = {}
    real = runner.time.time

    def program(ctx):
        monkeypatch.setattr(runner.time, "time", lambda: real() + 36000)    # the wall clock after ten hours asleep
        seen["left"] = ctx.seconds_left()
        ctx._guard_time()                                                  # does not raise: no working time has passed
        return {"status": "done"}

    out = Runtime(store, owner="a1").run(mid, program)
    assert out.get("status") != "checkpoint" and 1700 < seen["left"] <= 1800


# ---------------------------------------------------------------- B: a tool named under "name" is the tool


def test_b_a_call_tool_plan_may_name_its_tool_under_name():
    """2,638 planner replies on 2026-11-29 were refused for "'tool' is a required property"; each named it under "name"."""
    plan = {"action": "call_tool", "name": "web_search", "rationale": "look it up", "args": {"query": "x"}}
    assert validate(plan, goal.PLAN_SCHEMA) is None and validate(plan, goal.PLAN_SCHEMA_NESTED) is None
    fixed = goal.as_question_action(plan)
    assert fixed["tool"] == "web_search" and "name" not in fixed
    assert validate({"action": "call_tool", "rationale": "r", "args": {}}, goal.PLAN_SCHEMA) is not None
    both = goal.as_question_action({**plan, "tool": "web_fetch"})
    assert both["tool"] == "web_fetch"                       # an explicit tool wins; the name is left alone


# ---------------------------------------------------------------- C: a benchmark's value is read from the page it cites


def _research(step=8, s6_date="2026-11-25", s7_date="2026-11-13"):
    return {"kind": "tool", "tool": "web_research", "step": step, "args": {"queries": ["gold outlook"]},
            "result": {"sources": [
                {"id": "S6", "url": "https://example.org/morning-report", "date": s6_date, "title": "Daily report",
                 "passages": [{"text": "WTI crude at $82.05 a barrel; the lira held."}]},
                {"id": "S7", "url": "https://example.org/gold-goldman", "date": s7_date,
                 "title": "Bullion falls as Goldman sees $4,213 in early 2027",
                 "passages": [{"text": "Goldman Sachs forecasts gold at $4,213 an ounce for the first quarter of 2027."}]},
                {"id": "S8", "url": "https://example.org/old-outlook", "date": "2025-02-10", "title": "Old outlook",
                 "passages": [{"text": "UBS sees gold at $3,100 by end-2026."}]}]}}


def _history():
    fc = {"kind": "tool", "tool": "forecast_report", "step": 9, "args": {},
          "result": {"ok": True}, "full": {"forecast": {"last_observed": {"date": "2026-10-01", "value": 4105.0},
                                                        "point": [4120.0]}}}
    mb = {"kind": "tool", "tool": "market_benchmark", "step": 10, "args": {"kind": "gvz"},
          "result": {"kind": "gvz", "implied_vol_pct": 35.84,
                     "implied_range": [{"months": 1, "q10": 3621.4514, "q90": 4653.1137},
                                       {"months": 12, "q10": 3029.1779, "q90": 5562.9036}]}}
    return [_research(), fc, mb]


def test_c_a_figure_the_cited_page_does_not_hold_is_not_a_benchmark():
    """GOLD 203444: "Goldman $3,200/oz by end-2027" cited web_research step 9 source S6, a daily report with no forecast."""
    h = _history()
    made_up = {"source": "Goldman Sachs Commodity Research", "value": "$3,200/oz by end-2027",
               "evidence": "web_research step 9, source S6"}
    assert pq.trace_benchmark(made_up, h, "2026-10-01")["status"] == "value_not_found"
    # The real Goldman figure cited to the wrong source is found on the page that names Goldman.
    miscited = {**made_up, "value": "$4,213/oz in early 2027"}
    t = pq.trace_benchmark(miscited, h, "2026-10-01")
    assert t["status"] == "traced_elsewhere" and t["url"].endswith("gold-goldman")
    # Cited correctly (step 8, S7), it traces where it is cited.
    assert pq.trace_benchmark({**miscited, "evidence": "web_research step 8, source S7"}, h)["status"] == "traced"


def test_c_market_figures_trace_at_their_written_precision():
    h = _history()
    gvz = {"source": "Market-implied (GVZ options)", "value": "1-month 10-90 range $3,621-$4,653; vol 35.8%",
           "evidence": "market_benchmark step 11"}          # off by one: the named tool still finds the call
    assert pq.trace_benchmark(gvz, h)["status"] == "traced"
    wrong = {**gvz, "value": "12-month 10-90 range $2,847-$5,921"}     # worked out by the model, not the benchmark's
    assert pq.trace_benchmark(wrong, h)["status"] == "value_not_found"


def test_c_a_page_older_than_the_data_and_a_missing_value():
    h = _history()
    old = {"source": "UBS", "value": "$3,100 by end-2026", "evidence": "web_research step 8, source S8"}
    t = pq.trace_benchmark(old, h, pq.data_end(h))
    assert t["status"] == "older_than_data" and t["date"] == "2025-02-10" and t["data_end"] == "2026-10-01"
    gap = {"source": "Strategist targets", "value": "Not retrieved; primary sources blocked", "evidence": "plan step 4"}
    assert pq.trace_benchmark(gap, h)["status"] == "not_a_value"


# ---------------------------------------------------------------- D: the driver map keeps only traced benchmarks


def test_d_ground_benchmarks_drops_made_up_and_stale_figures_before_the_call():
    h = _history()
    args = {"action": "record", "target": "gold", "domain": "precious_metal", "findings": [],
            "benchmarks": [{"source": "Goldman Sachs", "value": "$3,200/oz by end-2027", "evidence": "web_research step 9, S6"},
                           {"source": "Goldman Sachs", "value": "$4,213 in early 2027", "evidence": "web_research step 9, S6"},
                           {"source": "UBS", "value": "$3,100 by end-2026", "evidence": "web_research step 8, source S8"},
                           {"source": "GVZ", "value": "$3,029-$5,563 at 12 months", "evidence": "market_benchmark"}]}
    out, notes = pq.ground_benchmarks(args, h)
    values = [b["value"] for b in out["benchmarks"]]
    assert values == ["$4,213 in early 2027", "$3,029-$5,563 at 12 months"]
    assert "read from https://example.org/gold-goldman" in out["benchmarks"][0]["evidence"]
    assert len(notes) == 2 and "not written in the page" in notes[0] and "dated 2025-02-10" in notes[1]
    same, none = pq.ground_benchmarks({"action": "plan", "target": "gold"}, h)
    assert none == [] and same == {"action": "plan", "target": "gold"}


def test_d_the_fundamentals_check_counts_only_traced_benchmarks():
    h = _history()
    rec = {"kind": "tool", "tool": "driver_map", "result": {"ok": True},
           "args": {"action": "record", "target": "gold price", "domain": "precious_metal",
                    "findings": [{"family": "real_rates", "signal": "10y TIPS", "kind": "researched", "direction": "down",
                                  "effect": "x", "evidence": "https://example.org/gold-goldman"}],
                    "benchmarks": [{"source": "JPMorgan", "value": "$3,400/oz by mid-2027", "evidence": "web_research step 9, S7"}]}}
    check = pq.check_fundamentals(h + [rec], "forecast the gold price")
    assert check is not None and check["ok"] is False
    assert "Benchmarks not counted: JPMorgan $3,400/oz by mid-2027 (value not found)" in check["detail"]


# ---------------------------------------------------------------- E: pages older than the data are marked and listed last


def test_e_older_pages_are_marked_and_sorted_after_newer_ones():
    sources = [{"url": "a", "date": "2023-11-08"}, {"url": "b", "date": "2026-11-20"}, {"url": "c", "date": None},
               {"url": "d", "date": "2026-10-15"}]
    out = research_tools.mark_older_than_data(sources, "2026-10-01")
    assert [s["url"] for s in out] == ["b", "c", "d", "a"]
    assert "before the data's last point 2026-10-01" in out[-1]["older_than_data"]
    assert research_tools.mark_older_than_data([{"url": "x", "date": "2001-01-01"}], None)[0].get("older_than_data") is None


def test_e_web_research_gets_the_forecast_data_end_when_left_out():
    h = _history()
    assert goal._fill_data_end("web_research", {"queries": ["q"]}, h)["data_end"] == "2026-10-01"
    assert goal._fill_data_end("web_research", {"queries": ["q"], "data_end": "2026-09-01"}, h)["data_end"] == "2026-09-01"
    assert goal._fill_data_end("web_fetch", {"url": "u"}, h) == {"url": "u"}
    assert goal._fill_data_end("web_research", {"queries": ["q"]}, []) == {"queries": ["q"]}


# ---------------------------------------------------------------- F: the official outlook, read and cited


def _imf_stub(url):
    import json as _json
    if url.endswith("/indicators"):
        return _json.dumps({"indicators": {"LUR": {"label": "Unemployment rate", "source": "World Economic Outlook (October 2026)"},
                                           "PCPIPCH": {"source": "World Economic Outlook (October 2026)"}}}).encode()
    ind = url.rsplit("/", 1)[-1]
    years = {str(y): round(4.0 + 0.1 * (y - 2020), 1) for y in range(2015, 2032)}
    return _json.dumps({"values": {ind: {"AUS": years, "VNM": {str(y): 2.2 for y in range(2015, 2032)}}}}).encode()


def test_f_the_outlook_keeps_published_years_and_projections_with_its_vintage():
    from prophet_agent.opendata import official_outlook as oo
    out = oo.outlook("Australia", ["LUR"], get=_imf_stub)
    lur = out["indicators"][0]
    assert out["vintage"] == "World Economic Outlook (October 2026)" and out["country"] == "AUS"
    assert [p["year"] for p in lur["published"]] == [2021, 2022, 2023, 2024, 2025]
    assert lur["projection"][0] == {"year": 2026, "value": 4.6} and lur["projection"][-1]["year"] == 2031
    assert oo.country_code("vnm") == "VNM" and oo.country_code("Viet Nam") == "VNM"
    import pytest
    with pytest.raises(ValueError):
        oo.outlook("Atlantis", ["LUR"], get=_imf_stub)


def test_f_the_harness_reads_the_outlook_once_for_an_unemployment_goal():
    from prophet_agent.runtime.runner import Tool
    tools = {"official_outlook": Tool("official_outlook", lambda a, k: {}, idempotent=True)}
    g = "Find Australia's monthly unemployment rate and forecast it month by month over the next 2 years with a range."
    step = goal._market_driver_step(g, [], tools)
    assert step["tool"] == "official_outlook" and step["args"] == {"country": "Australia", "indicators": ["LUR", "NGDP_RPCH", "PCPIPCH"]}
    done = [{"kind": "tool", "tool": "official_outlook", "args": step["args"], "result": {"kind": "imf_weo"}}]
    assert goal._market_driver_step(g, done, tools) is None
    assert goal._market_driver_step("Forecast the gold price over the next year", [], tools) is None


def test_f_the_outlook_counts_as_a_benchmark_and_is_set_beside_the_forecast():
    from prophet_agent.opendata import official_outlook as oo
    g = "Find Australia's monthly unemployment rate and forecast it month by month over the next 2 years with a range."
    res = oo.outlook("AUS", ["LUR"], get=_imf_stub)
    months = [f"{2026 + (10 + k) // 12}-{(10 + k) % 12 + 1:02d}-01" for k in range(26)]       # 2026-11 .. 2028-12
    pts = [4.3 + 0.01 * k for k in range(26)]
    fc = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True},
          "full": {"forecast": {"point": pts, "quantiles": {"0.1": [p - 0.3 for p in pts], "0.5": pts,
                                                             "0.9": [p + 0.3 for p in pts]},
                                "future_dates": months, "last_observed": {"date": "2026-10-01", "value": 4.3}}}}
    hist = [fc, {"kind": "tool", "tool": "official_outlook", "args": {"country": "AUS"}, "result": res}]
    line = pq.outlook_comparison(hist, pq.delivered_rows(hist), g)
    mean27 = sum(pts[2:14]) / 12
    assert line and "2027 IMF 4.7 vs forecast " + f"{mean27:.2f}" in line and "2028 IMF 4.8" in line and "2026" not in line.split(":")[1]
    assert pq.outlook_comparison(hist, pq.delivered_rows(hist), "Forecast the RBA cash rate") is None
    assert "official projection" in pq.pack_facts(hist, g)


# ---------------------------------------------------------------- G: a refused combination falls back to the backtest's rule


def test_g_a_series_too_short_for_the_combination_takes_the_rule_the_backtest_ranks_first(monkeypatch):
    """VNUNEMP 232627: 27 quarters, 8 steps; the combination could not be scored and TimesFM's centre stayed, though
    backtest_series ranked naive first (MASE 0.043 against 0.179). The baseline check blocked every answer."""
    from prophet_agent.runtime import contracts
    from prophet_agent.tools import data_tools, report_tool
    values = [2.2 + 0.01 * ((k * 7) % 5) for k in range(27)]          # synthetic quarterly level
    pts = [2.30 + 0.01 * k for k in range(8)]
    fc = {"point": pts, "quantiles": {"0.1": [p - 0.1 for p in pts], "0.5": pts, "0.9": [p + 0.1 for p in pts]},
          "config": {"horizon": 8}}
    bt = {"best_baseline": "naive", "origins": 3, "horizon": 8,
          "models": {"timesfm": {"mase": 0.179}, "naive": {"mase": 0.043}, "drift": {"mase": 0.09}}}
    monkeypatch.setattr(data_tools, "_rolling_with_price", lambda *a, **k: bt)
    out = report_tool._rule_fallback(fc, values, {"goal": "Vietnam unemployment"}, "too short: 0 origins fit", [])
    assert out["centre"]["rule"] == "naive" and out["point"] == [values[-1]] * 8
    assert out["combination_check"]["fallback"] == {**out["combination_check"]["fallback"], "rule": "naive", "mase": 0.043}
    assert abs((out["quantiles"]["0.9"][0] - out["quantiles"]["0.1"][0]) - 0.2) < 1e-6     # TimesFM's band width, recentred
    gate = contracts._baseline_gate({**out, "horizon": 8}, [bt])
    assert gate["ok"] is True
    # TimesFM ahead of every rule: no switch.
    monkeypatch.setattr(data_tools, "_rolling_with_price",
                        lambda *a, **k: {**bt, "models": {"timesfm": {"mase": 0.03}, "naive": {"mase": 0.043}}})
    assert report_tool._rule_fallback(fc, values, {}, "r", []) is None


# ---------------------------------------------------------------- H: a series too short for the lab is still measured


def test_h_a_driver_on_a_series_too_short_for_the_lab_gets_an_association_test(tmp_path, monkeypatch):
    """VNUNEMP 232627: 26 aligned quarters, one short of the lab's six folds; every driver was left unscored."""
    import importlib
    import json as _json
    import numpy as np
    from prophet_agent.forecast.types import Forecast
    from prophet_agent.tools import series_io
    dst = importlib.import_module("prophet_agent.tools.driver_scan_tool")
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    quarters = [f"{2020 + (k // 4)}-{3 * (k % 4) + 1:02d}-01" for k in range(27)]
    rng = np.random.default_rng(3)
    drv = list(np.round(np.cumsum(rng.normal(0, 1, 27)), 4))
    y = [2.2]
    for k in range(1, 27):                                  # the target's change follows the driver's change a period back
        y.append(round(y[-1] + 0.05 * ((drv[k - 1] - drv[k - 2]) if k >= 2 else 0) + rng.normal(0, 0.005), 4))
    run = "c" * 32
    (tmp_path / run / "out").mkdir(parents=True)
    (tmp_path / run / "out" / "series.json").write_text(_json.dumps({"series": {"vn": y}, "dates": {"vn": quarters}}))

    class Eng:
        def forecast_controlled(self, series, horizon, control):
            p = np.full(horizon, float(np.asarray(series)[-1]))
            return Forecast(p, np.tile(np.linspace(-1, 1, 9), (horizon, 1)) + p[:, None])

    rows = "\n".join(f"{d},{v}" for d, v in zip(quarters, drv))
    out = dst._run({"source": {"run_id": run, "file": "out/series.json"}, "goal": "Vietnam quarterly unemployment rate",
                    "horizon": 8}, "k", engine_factory=Eng, get=lambda u: ("observation_date,X\n" + rows).encode())
    assoc = [d for d in out["drivers"] if d["verdict"]["decision"] == "association_only"]
    assert assoc and out["adopted"] == []
    best = max(assoc, key=lambda d: abs(d["change_corr"]))
    assert best["change_corr"] > 0.5 and best["verdict"]["p_value"] < 0.05 and best["direction"] == "up"
    assert "association only" in dst.observe(out)["drivers"][0]
    assert pq._scanned_families([{"kind": "tool", "tool": "driver_scan", "args": {}, "result": dst.observe(out)}])


# ---------------------------------------------------------------- I: scenarios take dates for end and a level to hold


def test_i_a_hold_is_a_level_and_end_may_be_a_date():
    """AURATE 232627: end '2027-12-01' was refused (steps only) and 'RBA holds through 2027' was a shift of 0, refused."""
    from prophet_agent.forecast import scenarios as sc
    dates = [f"{2026 + (11 + k) // 12}-{(11 + k) % 12 + 1:02d}-01" for k in range(24)]     # 2026-12 .. 2028-11
    median = [4.85 - 0.02 * k for k in range(24)]                                          # a centre easing slowly
    out = sc.validate([{"name": "RBA holds through 2027", "probability": 0.3, "hold_at": 4.85, "start": "2027-01-01",
                        "end": "2027-12-01", "evidence": "market_benchmark step 5"},
                       {"name": "RBA cuts", "probability": 0.35, "shift": -0.25, "start": "2027-02", "end": "2027-12-01",
                        "evidence": "market_benchmark step 5"}], 24, dates, median)
    hold, cut = out
    assert hold["kind"] == "path" and hold["start"] == 2 and hold["end"] == 13
    assert abs(hold["shift_path"][12] - (4.85 - median[12])) < 1e-12
    assert cut["start"] == 3 and cut["end"] == 13
    import pytest
    with pytest.raises(ValueError, match="hold_at"):
        sc.validate([{"name": "flat", "probability": 0.2, "shift": 0, "evidence": "market_benchmark"}], 24, dates, median)
    with pytest.raises(ValueError, match="not both"):
        sc.validate([{"name": "x", "probability": 0.2, "shift": 0.1, "hold_at": 4.0, "evidence": "market_benchmark"}],
                    24, dates, median)


# ---------------------------------------------------------------- J: a file the full result lists was made


def test_j_a_chart_listed_only_in_the_full_result_counts_as_made():
    """EPL 232627: the view cut simulate_season's file list; the check said league_forecast.png was never made."""
    from prophet_agent.runtime import contracts
    from prophet_agent.tools import sports_tool
    full = {"files": [{"path": "out/league_forecast.png", "sha256": "f" * 64, "bytes": 9}], "teams": []}
    hist = [{"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"files": "1 files"}, "full": full}]
    assert contracts.check_answer_files("See league_forecast.png for the paths.", hist)["ok"] is True
    assert contracts.check_answer_files("See missing.png.", hist)["ok"] is False
    out = {"files": full["files"]}
    sports_tool._view_trims(out)[0]()
    assert out["files"] == ["out/league_forecast.png"]


# ---------------------------------------------------------------- K: a catalogue number is not a figure


def test_k_an_abs_catalogue_number_is_neither_a_latest_value_nor_a_figure():
    """AURATE 232627: "| External trade | ABS 5368.0, DFAT |" was read as the latest value and an untraced figure."""
    from prophet_agent.runtime import contracts, grounding
    rec = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True},
           "full": {"forecast": {"point": [4.8], "last_observed": {"date": "2026-11-30", "value": 4.83}}}}
    text = "The latest figures: | External trade | ABS 5368.0, DFAT | no usable latest figures |"
    assert not [c for c in contracts._latest_and_end(text, [rec]) if c["name"] == "answer_latest_value"]
    assert grounding.figures("Labour force (ABS Labour Force (6202.0)) and ABS cat. no. 6401.0") == []
    assert grounding.figures("the index rose to 6202.0") == ["6202.0"]


# ---------------------------------------------------------------- L: unemployment combinations leave drift out


def test_l_unemployment_has_no_drift_member_and_the_cash_rate_keeps_it():
    import numpy as np
    from prophet_agent.forecast import candidates as cd
    y = list(4.0 + 0.1 * np.sin(np.arange(200) / 7.0))
    lab, _, _ = cd.build(y, [], domain="labour_market", place="Australia")
    rate, _, _ = cd.build(y, [], domain="policy_rate", place="Australia")
    assert "drift" not in {c.name for c in lab} and "mean_reversion" in {c.name for c in lab}
    assert "drift" in {c.name for c in rate}


# ---------------------------------------------------------------- M: a quote belongs to the index it follows


def test_m_the_sp500_level_is_read_from_its_own_clause_and_a_year_is_not_a_level():
    """Round 20261129-232627 (SPX): the Nasdaq's 24,089.56 and the year in "quarter ended September 30, 2026" were read as
    S&P 500 levels, so a series ending at 7,397.88 was held as the wrong asset for the last four evaluations."""
    def page(date, text):
        return {"kind": "tool", "tool": "web_research", "args": {},
                "result": {"sources": [{"url": f"https://news.example/{date}", "date": date, "text": text}]}}
    pages = [page("2026-11-24", "The Nasdaq Composite leaped 6.51% to close at 24,089.56, while the S&P 500 jumped 4.73% "
                                "to 7,237.17, and the Russell 2000 rose 3.40% to 2,669.66."),
             page("2026-11-25", "The Dow gained 424.52 points to close at 50,019.83, while the S&P 500 fell 0.50% to 7,201.18."),
             page("2026-11-26", "The Nasdaq Composite was down 0.6% at 23,585.80, the S&P 500 was down 0.3%."),
             page("2026-11-27", "The fund lagged the S&P 500 Utilities Index for the quarter ended September 30, 2026. "
                                "The S&P 500 closed at 7,150.40 on Friday.")]
    fc = {"kind": "tool", "tool": "forecast_report", "args": {},
          "result": {"forecast": {"last_observed": {"date": "2026-11-01", "value": 7397.88}, "dates": ["2026-12-01"]}}}
    c = pq.check_price_anchor([fc] + pages, "Forecast the S&P 500 monthly over the next 24 months")
    assert c and c["ok"] and "median of 7201.18" in c["detail"] and "3 quotes" in c["detail"]
    target = pq._QUOTED_ASSETS[1][1]
    assert pq._asset_quote("The S&P 500 Utilities Index ended 2026 at 410.2.", target) is None
    assert pq._asset_quote("The S&P 500 ended 2026 near 7,100.", target) == 7100.0


# ---------------------------------------------------------------- N: the current Shiller file and its valuation reading


def _shiller_book(last_year: int, cape: float) -> bytes:
    import io
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["synthetic test workbook"])
    ws.append(["", "S&P"])
    ws.append(["", "Comp.", "", "", "", "", "Interest", "", "", "", "", "", "P/E10 or", "", "TR P/E10 or", "", "CAPE"])
    ws.append(["Date", "P", "D", "E", "CPI", "Fraction", "Rate GS10", "Price", "Dividend", "Price", "Earnings", "Earnings",
               "CAPE", "", "TR CAPE", "", "Yield"])
    months = [(y, m) for y in range(last_year - 1, last_year + 1) for m in range(1, 13)][:23]
    for i, (y, m) in enumerate(months):
        c = 15.0 if i == 0 else cape
        ws.append([float(f"{y}.{m:02d}"), 6000.0 + 10 * i, None, None, 300.0, y + m / 12, 4.5, None, None, None, None, None,
                   c, None, c + 2, None, 0.012])
    ws.append([None, "Nov price is Nov 12th close"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _fred_csv(first_year: int) -> bytes:
    lines = ["observation_date,SP500"]
    months = [(y, m) for y in range(first_year, first_year + 2) for m in range(1, 13)][:23]
    for i, (y, m) in enumerate(months):
        lines += [f"{y}-{m:02d}-{d:02d},{6000.0 + 10 * i}" for d in range(1, 17)]
    return ("\n".join(lines) + "\n").encode()


def test_n_the_page_gives_the_current_file_and_its_valuation_covers_the_family():
    """Round 20261129-232627 (SPX): the fixed address served a file ending September 2024; Shiller's page linked one ending
    November 2026. Every figure here is synthetic."""
    from prophet_agent.opendata import sp500_long
    new_url = "https://img1.wsimg.com/blobby/go/abc/downloads/0f0f/ie_data.xls?ver=1"
    bodies = {sp500_long.SHILLER_PAGE: b'<a href="//img1.wsimg.com/blobby/go/abc/downloads/0f0f/ie_data.xls?ver=1">ie_data</a>',
              new_url: _shiller_book(2026, 39.4), sp500_long.SHILLER_URLS[0]: _shiller_book(2024, 35.2),
              sp500_long.FRED_URL: _fred_csv(2025)}
    built = sp500_long.build(lambda u: bodies[u], "2026-11-30")
    v = built["valuation"]
    assert built["sources"][0] == new_url and v["source"] == new_url
    assert v["month"] == "2026-11" and v["cape"] == 39.4 and v["excess_cape_yield_pct"] == 1.2 and "stale" not in v
    assert v["notes"] == ["Nov price is Nov 12th close"] and v["cape_percentile"] == 100.0
    old = sp500_long.valuation(bodies[sp500_long.SHILLER_URLS[0]], "2026-11-30")
    assert old["month"] == "2024-11" and "24 months before" in old["stale"]
    call = {"kind": "tool", "tool": "official_series", "args": {"series": "sp500_monthly_long"},
            "result": {"series": "sp500_monthly_long", "valuation": v}}
    assert pq._read_families([call], "equity_index") == {"valuation"}
    stale = {**call, "result": {"series": "sp500_monthly_long", "valuation": old}}
    assert pq._read_families([stale], "equity_index") == set() and pq._read_families([call], "labour_market") == set()


# ---------------------------------------------------------------- O: a search no backend answered is asked once more


def test_o_a_query_every_backend_timed_out_on_is_asked_again(monkeypatch):
    """Eleven rounds: 472 empty research calls were timeouts and refused connections on every backend; asked again later,
    56 % found sources. Pages and hits here are synthetic."""
    from prophet_agent.research.fetch import Page
    from prophet_agent.research.search import Hit, SearchResult
    from prophet_agent.tools import research_tools as rt
    calls, waits = [], []

    def search(q, **kw):
        calls.append(q)
        if len([c for c in calls if c == q]) == 1 and "timeout" in q:
            return SearchResult([], diagnostics=["auto: TimeoutException: error sending request"], tried=["auto"])
        if "nothing" in q:
            return SearchResult([], diagnostics=["bing: no results"], tried=["bing"], answered=["bing"])
        return SearchResult([Hit(title="Gold steady", url=f"https://news.example/{len(calls)}", snippet="gold",
                                 source="bing", rank=1)], backend="bing", answered=["bing"])

    monkeypatch.setattr(rt, "web_search", search)
    monkeypatch.setattr(rt, "_sleep", waits.append)
    monkeypatch.setattr(rt, "registry_pages", lambda *a, **k: [])
    monkeypatch.setattr(rt, "fetch_page", lambda url: Page(url=url, ok=True, text="Gold traded near $4,050 on Monday. " * 40,
                                                           title="Gold", final_url=url))
    out = rt.web_research_tool({"queries": ["gold timeout price", "gold nothing price"], "family": "gold"}, "k")
    assert waits == [] and "retried_queries" not in out          # another query answered: the call is not empty, no wait
    calls.clear()
    out = rt.web_research_tool({"queries": ["gold timeout price", "silver timeout price"], "family": "gold"}, "k")
    assert waits == [rt.RETRY_WAIT_S] and out["retried_queries"] == 2 and rt.RETRY_WAIT_S > 90
    assert calls.count("gold timeout price") == 2 and out["sources"]


# ---------------------------------------------------------------- P: members that end far apart are stated


def test_p_members_ending_far_apart_are_stated_and_the_sentence_fixes_it():
    """Round 20261129-232627 (AURATE): members ended between 2.55 (reaction function) and 9.56 (drift) at 60 months.
    Every figure here is synthetic."""
    fc = {"kind": "tool", "tool": "forecast_report", "args": {},
          "result": {"combination": {"weights": {"reaction_function": 0.3, "drift": 0.3, "timesfm": 0.4},
                                     "members_final_median": {"reaction_function": [4.0, 2.5], "drift": [4.9, 9.5],
                                                              "timesfm": [4.5, 5.5]}},
                     "forecast": {"quantiles": {"0.1": [4.0, 1.8], "0.5": [4.6, 5.6], "0.9": [5.0, 7.4]},
                                  "future_dates": ["2026-12-31", "2031-11-30"]}}}
    bad = "The cash rate centre ends at 5.60 % in November 2031, within 1.80 to 7.40 %."
    c = pq.check_members_stated(bad, [fc])
    assert c and not c["ok"] and "reaction_function 2.50" in c["detail"] and "drift 9.50" in c["detail"]
    fixed = goal._mechanical_fixes(bad, [fc], [c])
    assert "reaction_function ends at 2.50 (weight 30.0%)" in fixed and "by 2031-11-30" in fixed
    assert pq.check_members_stated(fixed, [fc])["ok"]
    close = {**fc, "result": {**fc["result"], "combination": {**fc["result"]["combination"], "members_final_median": {
        "reaction_function": [4.0, 5.4], "drift": [4.9, 5.8], "timesfm": [4.5, 5.5]}}}}
    assert pq.check_members_stated(bad, [close]) is None


# ---------------------------------------------------------------- Q: a member's long-horizon band has a random-walk floor


def test_q_a_member_band_is_at_least_a_random_walk_band():
    """Round 20261129-232627 (AURATE): the reaction function's band held 26 % at 60 months. Synthetic series."""
    import numpy as np
    from prophet_agent.forecast import candidates as cd
    rng = np.random.default_rng(0)
    y = 5 + np.cumsum(rng.normal(0, 0.1, 400))
    q = cd._PathBand(y, lambda t, h: np.full(h, y[t - 1]), False, False)(400, 60)
    scale = cd._walk_scale(np.diff(y))
    assert abs(scale - 0.1) < 0.02
    assert q[-1, 8] - q[-1, 4] >= scale * np.sqrt(60) * cd.Z[8] - 1e-9
    steps = np.array([0.0] * 200 + [0.25] * 6 + [-0.25] * 4)        # a policy rate: most months unchanged
    assert cd._walk_scale(steps) == float(np.std(steps, ddof=1))


# ---------------------------------------------------------------- R: AUUNEMP's two false holds in round 20261130-101126


def test_r_the_centre_lines_span_and_a_spike_response_are_not_refused():
    from prophet_agent.runtime import grounding
    rows = [{"date": "2026-11-01", "point": 4.849, "q10": 4.625, "q90": 5.051},
            {"date": "2028-10-01", "point": 4.817, "q10": 2.848, "q90": 5.921}]
    fc = {"kind": "tool", "tool": "forecast_report", "args": {},
          "result": {"forecast": {"point": [r["point"] for r in rows],
                                  "quantiles": {"0.1": [r["q10"] for r in rows], "0.9": [r["q90"] for r in rows]},
                                  "future_dates": [r["date"] for r in rows]}}}
    ok = ("Over the next two years the forecast centre stays near 4.8–4.9%, but the likely range widens from 4.625–5.051% "
          "in November 2026 to 2.848–5.921% by October 2028.")
    assert pq.check_answer_ranges(ok, [fc])["ok"]
    wide = "Over the next two years the forecast centre stays near 3.9–5.9%, with a range of 2.848–5.921% by October 2028."
    assert not pq.check_answer_ranges(wide, [fc])["ok"]
    assert grounding.denied_findings("High-EPU regimes showed wider bands; no separate spike response was measured.") == []
    assert grounding.denied_findings("There were no outliers in the series.")


# ---------------------------------------------------------------- S: typed team lines the simulation does not hold go


def test_s_a_typed_line_of_team_figures_the_simulation_lacks_is_stripped():
    """Round 20261130-101126 (EPL): "Chelsea 63.2 (54-72), Newcastle 61.8 ..." and "Top-four probabilities: Arsenal 98.2%"
    were typed from memory; the simulation had Brighton fourth. Teams and figures here are synthetic."""
    from prophet_agent.runtime import league_table
    teams = [{"team": f"Club{i}", "current": 30 - i, "expected_final": 80.0 - 3 * i, "expected_position": 1.0 + i,
              "final": {"median": 80 - 3 * i, "p10": 72 - 3 * i, "p90": 88 - 3 * i}, "title": max(0.0, 0.5 - 0.1 * i),
              "top_places": max(0.0, 0.99 - 0.08 * i), "relegation": 0.0} for i in range(12)]
    sim = {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"teams": teams}}
    answer = ("Club0 lead the title race.\n"
              "- **Title probabilities**: Club0 50.0%, Club1 40.0%, Club2 30.0%.\n"
              "- **Expected final points**: Club0 80.0 (72-88), Club1 77.0 (69-85), Club5 71.3 (60-80), Club7 70.9.\n"
              "- **Top-four probabilities**: Club0 98.2%, Club1 91.0%, Club2 83.0%.\n"
              "- **xG difference**: Club0 +8.34, Club1 +9.02, Club2 +6.37.")
    out = league_table.strip_team_tables(answer, [sim])
    assert "Title probabilities" in out and "xG difference" in out
    assert "Expected final points" not in out and "Top-four" not in out
    assert out.count("computed table below") == 1


# ---------------------------------------------------------------- T: the forecast uses the newest official series held


def test_t_a_forecast_from_older_data_than_the_official_series_is_held():
    """Round 20261130-101126 (VNUNEMP): official_series held the rate to 2026-Q3; the forecast used ILOSTAT ending 2024-Q4.
    Figures here are synthetic."""
    official = {"kind": "tool", "tool": "official_series", "args": {"series": "vn_unemployment_quarterly"},
                "result": {"series": "vn_unemployment_quarterly"},
                "full": {"series": "vn_unemployment_quarterly", "label": "Vietnam unemployment, quarterly", "last": "2026-Q3",
                         "values": [{"period": "2026-Q3", "date": "2026-07-01", "value": 2.2}],
                         "source": {"file": "out/series_official.json", "run_id": "r1"}}}
    def fc(last):
        return {"kind": "tool", "tool": "forecast_report", "args": {},
                "result": {"forecast": {"last_observed": {"date": last, "value": 1.5}}}}
    c = pq.check_newest_series([official, fc("2024-10-01")])
    assert c and not c["ok"] and "2026-Q3 (2.2)" in c["detail"] and "out/series_official.json" in c["detail"]
    assert pq.check_newest_series([official, fc("2026-07-01")])["ok"]
    assert pq.check_newest_series([fc("2024-10-01")]) is None
    assert pq._period_start("2026-Q3") == "2026-07-01" and pq._period_start("2026-11") == "2026-11-01"


# ---------------------------------------------------------------- U: the cash rate's scan reads inflation and GDP from the RBA


def test_u_rba_drivers_are_parsed_and_read_a_quarter_after_their_period():
    """Round 20261130-101126 (AURATE): inflation and activity were "not scored (sources unreachable)". Figures synthetic."""
    import importlib
    from prophet_agent.opendata import driver_series as ds
    ids = [c["id"] for c in ds.candidates("policy_rate", "Australia")]
    assert ids[:2] == ["GCPIOCPMTMYP", "GGDPCVGDPY"]
    g1 = next(c for c in ds.candidates("policy_rate", "Australia") if c["id"] == "GCPIOCPMTMYP")
    assert g1["format"] == "rba" and g1["lag_days"] == ds.QUARTERLY_LAG_DAYS and "g1-data.csv" in g1["url"]
    assert ds.shifted([("2026-09-30", 3.7)], 92) == [("2026-12-31", 3.7)]
    # the June quarter's figure (released late July) is first read in October, the September quarter's in January
    months = ["2026-09-01", "2026-10-01", "2026-11-01", "2026-12-01", "2027-01-01"]
    assert ds.aligned(months, ds.shifted([("2026-06-30", 3.0), ("2026-09-30", 3.7)], 92)) == [None, 3.0, 3.0, 3.0, 3.7]
    dst = importlib.import_module("prophet_agent.tools.driver_scan_tool")
    body = b"Title,Trimmed mean\nSeries ID,GCPIOCPMTMYP\n30-Jun-2026,3.0\n30-Sep-2026,3.7\n"
    from prophet_agent.opendata.market_benchmark import parse_f1
    assert parse_f1(body)["GCPIOCPMTMYP"] == [("2026-06-30", 3.0), ("2026-09-30", 3.7)]
    assert "parse_f1" in open(dst.__file__).read()


# ---------------------------------------------------------------- V: a figure called the target must be the target


def test_v_the_monthly_mean_is_not_the_target_on_a_day_after_the_decision():
    """Round 20261130-101126 (AURATE): "The RBA cash rate target was 4.83% on 30 November 2026"; the target was 4.85."""
    dl = {"kind": "tool", "tool": "download_open_data", "args": {},
          "result": {"target_in_force": "4.85 per cent, in force since 2026-11-04"}}
    fc = {"kind": "tool", "tool": "forecast_report", "args": {},
          "result": {"forecast": {"last_observed": {"date": "2026-11-01", "value": 4.83}}}}
    bad = "The RBA cash rate target was **4.83%** on 30 November 2026."
    assert not pq.check_current_rate(bad, [dl, fc])["ok"]
    assert "4.85%" in pq.fix_current_rate(bad, [dl, fc])
    assert pq.check_current_rate("November's monthly mean of the cash rate target is 4.83%.", [dl, fc])["ok"]
    assert pq.check_current_rate("The cash rate target was 0.10% on 3 May 2022.", [dl, fc])["ok"]


# ---------------------------------------------------------------- W: a sentence denying a flagged finding is rewritten


def test_w_a_denial_of_flagged_level_shifts_is_rewritten_from_the_scan(tmp_path):
    """Round 20261130-111357 (AUUNEMP): "no missing values and no level shifts were detected" against three level shifts.
    The scan and ledger here are synthetic."""
    import json as _json
    from prophet_agent.runtime import contracts
    run = "b" * 32
    (tmp_path / run / "out").mkdir(parents=True)
    scan = {"findings": [{"id": "changepoints.level_shift", "severity": "major",
                          "evidence": {"count": 2, "breaks": [{"at": "1999-11-01"}, {"at": "2021-11-01"}]}}]}
    ledger = [{"stage": "outliers and level shifts", "finding": "changepoints.level_shift",
               "decision": "Kept as genuine regime changes. Breaks at 1991 and 2008 match recessions."}]
    (tmp_path / run / "out" / "scan.json").write_text(_json.dumps(scan))
    (tmp_path / run / "out" / "ledger.json").write_text(_json.dumps(ledger))
    cell = {"kind": "tool", "tool": "sandbox_python", "args": {},
            "result": {"run_id": run, "outputs": ["out/scan.json", "out/ledger.json"]}}
    answer = "- The scan flagged outliers; no missing values and no level shifts were detected. The series was used as-is."
    assert not all(c["ok"] for c in contracts._scan_contradictions(answer, [cell], tmp_path))
    fixed = contracts.fix_scan_denials(answer, [cell], tmp_path)
    assert ("the data scan found 2 level shifts (1999-11-01, 2021-11-01) (decided: Kept as genuine regime changes); "
            "no missing values or gaps.") in fixed
    assert "1991" not in fixed and all(c["ok"] for c in contracts._scan_contradictions(fixed, [cell], tmp_path))


# ---------------------------------------------------------------- X: judgement probabilities are labelled from the record


def test_x_judgement_probabilities_are_labelled_by_the_finish():
    """Round 20261130-111357 (AUUNEMP) was held on "say the probabilities are judgement". Scenarios synthetic."""
    web = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://news.example/rba"},
           "result": {"text": "Economists see a further hike to 5.10 per cent by mid-2027."}}
    sc = {"kind": "tool", "tool": "scenario_forecast", "result": {"forecast": {}},
          "args": {"scenarios": [{"name": "RBA hikes further", "probability": 0.3, "shift": 0.25,
                                  "evidence": "https://news.example/rba"}]}}
    answer = "The rate is forecast to stay near 4.6%."
    c = pq.check_scenarios_traced(answer, [web, sc])
    assert c and not c["ok"] and "judgement" in c["detail"]
    fixed = goal._mechanical_fixes(answer, [web, sc], [c])
    assert "judgement, not market prices: RBA hikes further 30%." in fixed
    assert pq.check_scenarios_traced(fixed, [web, sc])["ok"]


# ---------------------------------------------------------------- Y: a quarterly forecast gets a derived monthly table


def test_y_a_monthly_goal_on_a_quarterly_forecast_gets_a_derived_monthly_table():
    """Round 20261130-111357 (VNUNEMP): drafts gave and then dropped a monthly path. Figures synthetic."""
    from prophet_agent.runtime import monthly_path
    fc = {"kind": "tool", "tool": "forecast_report", "args": {},
          "result": {"forecast": {"point": [2.22, 2.25], "quantiles": {"0.1": [2.19, 2.18], "0.9": [2.28, 2.30]},
                                  "future_dates": ["2026-10-01", "2027-01-01"]}}}
    goal_text = "Find Vietnam's monthly unemployment rate and forecast it month by month over the next 2 years"
    table = monthly_path.derived_markdown([fc], goal_text)
    assert table.startswith(monthly_path.HEADER) and "| 2026-12 | 2026-Q4 | 2.22 | 2.19 to 2.28 |" in table
    assert "| 2027-03 | 2027-Q1 | 2.25 | 2.18 to 2.30 |" in table and table.count("\n| 20") == 6
    assert monthly_path.derived_markdown([fc], "Forecast Vietnam's quarterly unemployment") == ""
    monthly = {**fc, "result": {"forecast": {**fc["result"]["forecast"], "future_dates": ["2026-11-01", "2026-12-01"]}}}
    assert monthly_path.derived_markdown([monthly], goal_text) == ""
    assert "appended to the answer by code" in pq.pack_facts([fc], goal_text)


# ---------------------------------------------------------------- Z: scenario lines and pinned simulation facts (EPL)


def test_z_a_scenario_probability_is_not_a_team_probability_and_the_simulation_is_pinned():
    """Round 20261130-111357 (EPL). Teams and figures synthetic."""
    from prophet_agent.runtime import contracts
    teams = [{"team": "Arsenal", "expected_final": 83.5, "final": {"p10": 75, "p90": 92}, "title": 0.755, "top_places": 0.996,
              "relegation": 0.0},
             {"team": "Chelsea", "expected_final": 60.0, "final": {"p10": 52, "p90": 68}, "title": 0.007, "top_places": 0.12,
              "relegation": 0.001}]
    sim = {"kind": "tool", "tool": "simulate_season", "args": {},
           "result": {"teams": teams, "files": ["out/league_forecast.csv", "out/league_forecast.png"], "run_id": "r9"}}
    scenarios = ("- Key Arsenal player injury: 15% probability; title probability -10 to -15 pp.\n"
                 "- Chelsea new squad clicks early: 20% probability; top-4 probability rises from 12% to 25-30%.")
    assert contracts._team_probabilities(scenarios, [sim]) == []
    wrong = contracts._team_probabilities("- Arsenal title chance: 81%", [sim])
    assert wrong and "81%" in wrong[0]["detail"]
    facts = pq.pack_facts([sim], "Who will win the Premier League?")
    assert "season simulation run r9: files out/league_forecast.csv, out/league_forecast.png" in facts
    assert "simulated Arsenal: expected final 83.5 points (10-90 75 to 92); title 75.5%, top_places 99.6%" in facts


def test_r_stay_near_describes_the_centre_span():
    rows = [{"date": "2026-11-01", "point": 4.83, "q10": 4.58, "q90": 5.05},
            {"date": "2028-10-01", "point": 5.09, "q10": 3.14, "q90": 6.68}]
    fc = {"kind": "tool", "tool": "forecast_report", "args": {},
          "result": {"forecast": {"point": [r["point"] for r in rows],
                                  "quantiles": {"0.1": [r["q10"] for r in rows], "0.9": [r["q90"] for r in rows]},
                                  "future_dates": [r["date"] for r in rows]}}}
    ok = "The rate is forecast to stay near 4.8–5.1% over the next two years, with a 10–90% range of 3.14–6.68% by October 2028."
    assert pq.check_answer_ranges(ok, [fc])["ok"]
    bad = "The rate is forecast to stay near 3.0–6.0% over the next two years, with a 10–90% range of 3.14–6.68% by October 2028."
    assert not pq.check_answer_ranges(bad, [fc])["ok"]
