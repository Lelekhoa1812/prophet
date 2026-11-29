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
