"""Round 20261128-125459: stale data presented as a forecast (VNUNEMP) and a latest value the series does not hold (AUUNEMP)."""
from __future__ import annotations

from prophet_agent.runtime import contracts, prediction_quality as pq


def _fc(last: str, future: list[str], value: float = 1.452) -> list[dict]:
    return [{"kind": "tool", "tool": "forecast_report", "args": {},
             "result": {"forecast": {"last_observed": {"date": last, "value": value}, "point": [value] * len(future),
                                     "future_dates": future}}}]


QUARTERS = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30", "2026-12-31"]


def test_a_forecast_whose_first_periods_are_past_must_say_when_the_data_ends():
    hist = _fc("2024-12-31", QUARTERS)
    c = pq.check_data_fresh("The quarterly forecast for 2023-Q4 to 2025-Q3 is about 1.5%.", hist, today="2026-11-28")
    assert c and not c["ok"] and "7 of the 8 forecast periods" in c["detail"] and "newer data" in c["detail"]
    ok = pq.check_data_fresh("The latest quarter in the data is Q4 2024; later quarters are estimates.", hist, today="2026-11-28")
    assert ok and ok["ok"]
    assert pq.check_data_fresh("x", _fc("2026-10-01", ["2026-11-01", "2026-12-01"]), today="2026-11-28") is None


def test_the_check_runs_with_the_other_prediction_checks():
    names = [c["name"] for c in pq.prediction_checks(_fc("2024-12-31", QUARTERS), "", "a forecast")]
    assert "data_end_stated" in names


def test_a_latest_official_figure_after_the_number_is_read():
    obs = _fc("2026-10-01", ["2026-11-01"], value=4.865)
    bad = contracts._latest_and_end("The rate was **4.1% in October 2026** (the latest official figure).", obs)
    assert bad and bad[0]["name"] == "answer_latest_value" and "gives 4.1 as" in bad[0]["detail"]
    assert contracts._latest_and_end("The rate was **4.9% in October 2026** (the latest official figure).", obs) == []
    assert contracts._latest_and_end("The latest official figure is 4.1% for October 2026.", obs)


def test_an_answer_written_after_refused_finishes_is_checked_and_rewritten_once():
    """Round 20261128-125459: AUUNEMP and EPL ended through the refused-finish path, where no answer check ran."""
    from prophet_agent.runtime import goal
    hist = _fc("2026-10-01", ["2026-11-01"], value=4.865)
    bad = "Unemployment was **4.1% in October 2026** (the latest official figure)."
    assert "answer_latest_value" in [c["name"] for c in goal._gap_answer_claims(bad, hist, "")]
    seen = {}

    def compose(ctx, brain, step, g, history, memo, context, draft, bad=None, fixes=None):
        seen.update(step=step, fixes=fixes)
        return "Unemployment was 4.9% in October 2026 (the latest official figure)."

    real = goal._compose
    goal._compose = compose
    try:
        text, wrong = goal._checked_gap_answer(None, None, "d0", 7, "", hist, None, "", bad)
    finally:
        goal._compose = real
    assert seen["step"] == "gapclaims:d0:7" and "4.865" in seen["fixes"]
    assert wrong == [] and "4.9%" in text


def test_a_market_probability_must_cite_a_page_the_mission_fetched():
    """Round 20261128-125459 (AUUNEMP): a 25 % "market" probability cited an ASX page no call fetched."""
    scen = {"kind": "tool", "tool": "scenario_forecast", "result": {"forecast": {}},
            "args": {"pack": "r", "scenarios": [
                {"name": "RBA cuts earlier", "probability": 0.25, "probability_source": "market",
                 "evidence": "https://www.asx.com.au/markets/trade-our-derivatives-market/futures-market/rba-rate-tracker"},
                {"name": "Hike again", "probability": 0.2, "probability_source": "judgement", "evidence": "my view"}]}}
    c = pq.check_market_probability([scen])
    assert c and not c["ok"] and "RBA cuts earlier" in c["detail"] and "Hike again" not in c["detail"]
    fetched = {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://www.asx.com.au/markets/trade-our-derivatives-"
                                                                     "market/futures-market/rba-rate-tracker"},
               "result": {"text": "Implied probability of a cut: 25%."}}
    assert pq.check_market_probability([fetched, scen])["ok"]
    driver_map = {"kind": "tool", "tool": "driver_map", "args": {"scenarios": [scen["args"]["scenarios"][0]]}, "result": {}}
    assert not pq.check_market_probability([driver_map, scen])["ok"]      # the model's own record is not a fetch


def test_the_composer_gives_no_example_path_to_copy():
    """Round 20261128-125459 (AURATE): a lane answer ended with "sales.xlsx > Q3 > units [1]", the composer's example."""
    from prophet_agent.prompts import current
    text = current("composer").text
    assert "sales.xlsx" not in text and "<file> > <sheet> > <column>" in text


def test_a_price_series_far_from_the_quotes_the_mission_read_is_held():
    """Round 20261128-125459 (GOLD): a $/mt column ending at 6,775 was forecast as gold while spot gold was near $3,650."""
    def page(date, text):
        return {"kind": "tool", "tool": "web_research", "args": {},
                "result": {"sources": [{"url": f"https://news.example/{date}", "date": date, "text": text}]}}
    pages = [page("2026-11-24", "Gold ended Monday at about $3,634, up about 3.1% on the day."),
             page("2026-11-25", "Spot gold was down 3% to $3,445.89 per ounce by 11:13 a.m."),
             page("2026-11-26", "Gold traded near $3,570 an ounce at 8:30 a.m. UBS sees gold at $5,000 by end-2027."),
             page("2026-11-27", "Goldman expects gold to reach $4,650. The 24K gold price is ₹12,655 per gram.")]
    g = "Forecast the gold price month by month over the next year"
    wrong = _fc("2026-07-01", ["2026-08-01"], value=6775.0) + pages
    c = pq.check_price_anchor(wrong, g)
    assert c and not c["ok"] and "median of 3570" in c["detail"] and "3 quotes" in c["detail"]
    right = _fc("2026-10-01", ["2026-11-01"], value=4105.0) + pages
    assert pq.check_price_anchor(right, g)["ok"]
    assert pq.check_price_anchor(wrong, "Forecast Australia's unemployment rate") is None


def test_a_missing_file_hint_names_where_each_mounted_file_came_from(tmp_path):
    """Round 20261128-151151 (EPL): three seasons mounted as E0.csv, E0_2.csv, E0_3.csv; the lead could not tell them apart."""
    import json as _json
    from prophet_agent.tools import sandbox_tool
    folder = tmp_path / "ds1"
    folder.mkdir()
    (folder / "data.csv").write_text("a,b\n1,2\n")
    (folder / "meta.json").write_text(_json.dumps({"provenance": {"url": "https://www.football-data.co.uk/mmz4281/2425/E0.csv"}}))
    run = sandbox_tool.make_run({"E0_2.csv": folder / "data.csv"})
    res = run({"code": "import pandas as pd\npd.read_csv('in/epl_results.csv')\n"}, "k")
    seen = sandbox_tool.observe(res)
    assert "in/E0_2.csv (from https://www.football-data.co.uk/mmz4281/2425/E0.csv)" in seen["hint"]


def test_a_series_indexed_by_date_strings_keeps_its_dates_and_an_undated_save_says_so(tmp_path, monkeypatch, capsys):
    """Round 20261128-151151 (AUUNEMP): two saves wrote an empty dates list and driver_scan could not align drivers."""
    import json as _json
    import pandas as pd
    from prophet_agent.sandbox import prophet_lib as pl
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    pl.save_series(pd.Series([4.1, 4.3, 4.9], index=["2026M08", "2026M09", "2026M10"]), "out/a.json", name="u")
    assert _json.loads((tmp_path / "out/a.json").read_text())["dates"] == ["2026-08-01", "2026-09-01", "2026-10-01"]
    assert "saved without dates" not in capsys.readouterr().out
    pl.save_series([4.1, 4.3], "out/b.json", freq="MS")
    assert "saved without dates" in capsys.readouterr().out


def test_a_moving_line_called_flat_is_described_by_its_own_values():
    """Round 20261128-151151: SPX and AUUNEMP ended partial on a flat claim both rewrites kept."""
    point = [7201.0 + 40 * k for k in range(24)]
    pack = {"kind": "tool", "tool": "forecast_report", "args": {}, "result": {"ok": True},
            "full": {"forecast": {"point": point, "quantiles": {"0.1": [p - 300 for p in point], "0.9": [p + 300 for p in point]}}}}
    text = ("The S&P 500 is forecast to reach 8,121. The history shows no repeating pattern, so the centre line is a level "
            "(the drift baseline). The raw TimesFM line was flat.")
    fixed = contracts.replace_flat_claims(text, [pack])
    assert "centre line is a level" not in fixed and "rises from 7,201 at the first forecast step to 8,121 at the last" in fixed
    assert "The raw TimesFM line was flat." in fixed
    assert contracts._flat_claim_after_tilt(fixed, [pack]) is None
    level = {**pack, "full": {"forecast": {"point": [5.0] * 24, "quantiles": {"0.1": [4.0] * 24, "0.9": [6.0] * 24}}}}
    assert contracts.replace_flat_claims(text, [level]) == text


def test_rupee_quotes_with_lakh_grouping_are_not_read_as_dollar_levels():
    """Round 20261204-090648 (GOLD): "Rs 1,26,631 per 10 grams" was read as 26,631 and three such MCX quotes outvoted three dollar quotes,
    so a series ending at 3,821 (spot gold near 3,650) was held as the wrong asset."""
    def page(date, text):
        return {"kind": "tool", "tool": "web_research", "args": {},
                "result": {"sources": [{"url": f"https://news.example/{date}", "date": date, "text": text}]}}
    pages = [page("2026-12-03", "MCX gold futures scheduled for February 2027 expiry traded volatile on Thursday to around Rs 1,26,631 per 10 "
                                "grams with nearly 0.4% decline."),
             page("2026-12-03", "MCX gold erased its early gains of Rs 1,27,832 per 10 grams intraday high."),
             page("2026-12-03", "Gold rate down by Rs 51,680 from January all-time high: Is it time to buy?"),
             page("2026-12-02", "Meanwhile, spot gold traded around $3,650 per ounce and in red."),
             page("2026-12-02", "COMEX gold February futures traded at $3,649.50 an ounce at 09:25 UK time on December 2, 2026."),
             page("2026-12-02", "Spot gold recovered from early losses on Wednesday, trading at $3,621.23 an ounce by mid-morning.")]
    c = pq.check_price_anchor(_fc("2026-11-30", ["2026-12-31"], value=3821.0) + pages, "Forecast the gold price month by month")
    assert c and c["ok"] and "3 quotes" in c["detail"] and "median of 3649.5" in c["detail"]
    target = pq._QUOTED_ASSETS[0][1]
    assert pq._asset_quote("Gold traded around Rs 1,26,631 per 10 grams.", target) is None
    assert pq._asset_quote("Gold traded around 1,26,631 in the evening.", target) is None
    assert pq._asset_quote("Spot gold traded around $3,650 per ounce.", target) == 3650.0
