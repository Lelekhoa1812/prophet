"""Repairs from the audit of panel round 20261129-163137.

Every series, table, season and file here is synthetic and built in the test; no figure is an observed result.
"""
import datetime as dt

from prophet_agent.forecast.sports import Match
from prophet_agent.opendata import sp500_long, store
from prophet_agent.prompts import current
from prophet_agent.runtime import contracts, goal, league_table
from prophet_agent.runtime import answer_facts
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.tools import report_tool, sports_tool

CASH_GOAL = ("Find Australia's official interest rate (the Reserve Bank of Australia cash rate target) and forecast it over "
             "the next 5 years with a range.")


def _pack(point, q10, q90, future=None, args=None):
    future = future or [f"2027-{k:02d}-28" for k in range(1, len(point) + 1)]
    fc = {"point": point, "quantiles": {"0.1": q10, "0.5": point, "0.9": q90}, "future_dates": future,
          "last_observed": {"date": "2026-10-31", "value": point[0]}}
    return {"kind": "tool", "tool": "forecast_report", "args": args or {}, "result": {"ok": True}, "full": {"forecast": fc}}


# ---------------------------------------------------------------- A: a stored download from an older landing


def test_a_the_landing_version_moved_with_the_daily_months():
    """AURATE reused a cash-rate table stored before the F1 daily months were added, so November was missing."""
    assert store.LANDING_VERSION >= 3


# ---------------------------------------------------------------- B: the report knows a rate is a level


def test_b_a_rate_named_by_its_code_is_a_level_when_the_goal_says_so():
    assert report_tool._is_level({"goal": CASH_GOAL}, "FIRMMCRT") is True
    assert report_tool._is_level({"goal": "Forecast monthly units sold by our shop"}, "units") is False
    head = report_tool._headline({"point": [4.7, 4.8], "quantiles": {"0.1": [4.5, 4.5], "0.9": [4.9, 5.1]},
                                  "health": {"verdict": "ok"}, "level": True})
    assert head["total"] is None and "level" in head["withheld"]
    assert report_tool.total_range({"point": [4.7], "quantiles": {"0.1": [4.5], "0.9": [4.9]}, "level": True}) is None


def test_b_a_moving_combination_is_not_called_flat():
    fc = {"point": [4.68, 4.9, 5.2, 5.47], "quantiles": {"0.1": [4.5, 4.4, 4.3, 4.2], "0.9": [4.8, 5.3, 5.8, 6.2]},
          "health": {"verdict": "flat_expected", "causes": ["no repeating pattern"]}}
    out = report_tool._health_of_delivered(fc, "combination")
    assert out["health"]["verdict"] == "ok" and out["health"]["timesfm_verdict"] == "flat_expected"
    assert "rises from 4.68 to 5.47" in out["health"]["causes"][0]
    assert report_tool._health_of_delivered(fc, "timesfm") is fc           # TimesFM's own line keeps its verdict
    flat = {**fc, "point": [4.7, 4.7, 4.71, 4.7]}
    assert report_tool._health_of_delivered(flat, "combination") is flat


# ---------------------------------------------------------------- C: one pack's range in the accuracy paragraph


def test_c_no_average_range_from_a_pack_a_scenario_replaced():
    rows = [{"step": k, "point": 4.9, "q10": 4.0, "q90": 5.8} for k in range(1, 4)]
    rep = {"kind": "tool", "tool": "forecast_report", "args": {},
           "result": {"table": {"rows": rows, "rows_omitted": 0}, "total_range_80": {"centre": 14.7}}}
    bt = {"kind": "tool", "tool": "backtest_series", "args": {},
          "result": {"horizon": 3, "total_error": {"variance_ratio": 2.0, "origins": 12, "held_measured": 9}}}
    assert contracts._measured_total([bt, rep]) is not None
    sc = {"kind": "tool", "tool": "scenario_forecast", "args": {}, "result": {"end": {"q10": 2.6, "q90": 6.2}}}
    assert contracts._measured_total([bt, rep, sc]) is None


def test_c_the_simple_rule_sentence_names_the_delivered_centre():
    hist = [_pack([1.0, 1.1], [0.9, 0.9], [1.1, 1.3], args={"centre": "combination"})]
    orig = contracts.trust_facts
    contracts.trust_facts = lambda h: {"timesfm_mase": 1.2, "baseline_mase": 1.0, "best_baseline": "naive", "origins": 7,
                                       "horizon": 60, "verdict": "baseline_better", "backtest_coverage": 0.55}
    try:
        text = contracts.trust_statement(hist)
    finally:
        contracts.trust_facts = orig
    assert "TimesFM's range as the band" not in text and "backtest-weighted combination" in text
    assert current("composer").version == "composer.v16"


# ---------------------------------------------------------------- D: every range the answer gives is the pack's


GOLD_PACK = _pack([4121.0, 4300.0, 4540.0], [3911.0, 3700.0, 3649.0], [4396.0, 5021.0, 5730.0],
                  future=["2026-11-30", "2027-04-30", "2027-10-31"])


def test_d_a_range_tied_to_the_wrong_step_is_found_and_fixed():
    """GOLD: "starts at $3,649 - $5,730 in month 1 and widens to $2,710 - $5,333 by month 3"."""
    answer = ("The forecast centres on a rising path, with a 10-90% range that starts at **$3,649 - $5,730** in month 1 and "
              "widens to **$2,710 - $5,333** by month 3.")
    c = pq.check_answer_ranges(answer, [GOLD_PACK])
    assert c["ok"] is False and "step 1" in c["detail"] and "step 3" in c["detail"]
    fixed = pq.fix_named_ranges(answer, [GOLD_PACK])
    assert "$3,911 - $4,396** in month 1" in fixed and "$3,649 - $5,730** by month 3" in fixed
    assert pq.check_answer_ranges(fixed, [GOLD_PACK])["ok"] is True


def test_d_unnamed_ranges_market_ranges_and_rounding():
    # Owner, 1 January 2027: a range tied to no step no longer blocks. Panel missions failed only because the check read a
    # central bank's target band and banks' own forecasts as forecast ranges. It is a note under the answer instead.
    unnamed = "The likely range is 2,000 to 3,000 over the year."
    c = pq.check_answer_ranges(unnamed, [GOLD_PACK])
    assert c["ok"] is True
    assert "2,000 to 3,000" in (answer_facts.untooled_ranges(unnamed, [GOLD_PACK]) or "")
    assert pq.fix_named_ranges(unnamed, [GOLD_PACK]) == unnamed               # left for the composer
    market = "The options market implies a range of 3,029 to 5,563 a year ahead."
    assert pq.check_answer_ranges(market, [GOLD_PACK]) is None or pq.check_answer_ranges(market, [GOLD_PACK])["ok"]
    rounded = "By October 2027 the range is 3,650 to 5,730."
    assert pq.check_answer_ranges(rounded, [GOLD_PACK])["ok"] is True
    outside = "## Outside context\n- A bank sees a range of 3,500 to 3,700."
    assert pq.check_answer_ranges(outside, [GOLD_PACK]) is None


def test_d_a_scenario_pack_is_the_delivered_one():
    sc = {"kind": "tool", "tool": "scenario_forecast", "args": {},
          "result": {"table": [{"date": "2026-11-30", "median": 4.85, "q10": 4.6, "q90": 5.09},
                               {"date": "2028-10-31", "median": 4.86, "q10": 2.62, "q90": 6.18}],
                     "end": {"q10": 2.62, "q90": 6.18}, "base_end": {"q10": 2.9, "q90": 5.96}}}
    hist = [GOLD_PACK, sc]
    assert [r["q90"] for r in pq.delivered_rows(hist)] == [5.09, 6.18]
    assert pq.check_answer_ranges("At the end of the horizon the range is 2.62% to 6.18%.", hist)["ok"] is True
    assert pq.check_answer_ranges("The base case range is 2.90% to 5.96% at the end.", hist)["ok"] is True


# ---------------------------------------------------------------- E: this season's xG and prices; the observed table


def test_e_this_seasons_signals_are_attached_to_the_played_matches():
    played = [Match("2026-08-21", "Arsenal", "Spurs", 2, 0), Match("2026-08-22", "Man Utd", "Chelsea", 1, 1)]
    remaining = [Match("2027-05-20", "Spurs", "Arsenal", None, None)]
    csv = ("Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,HxG,AxG,AvgCH,AvgCD,AvgCA\n"
           "E0,21/08/2026,Arsenal,Tottenham,2,0,2.1,0.6,1.5,4.2,6.5\n"
           "E0,22/08/2026,Man United,Chelsea,1,1,1.2,1.4,2.6,3.4,2.7\n")
    out, info = sports_tool._auto_signals(played + remaining, None, "E0", lambda url: csv.encode())
    assert info["matched"] == 2 and info["source"].endswith("/2627/E0.csv")
    assert out[0].xg == (2.1, 0.6) and out[0].market is not None and out[0].home_goals == 2
    assert out[2].xg is None                                                 # unplayed rows keep no signal
    again, info2 = sports_tool._auto_signals(out, None, "E0", lambda url: csv.encode())
    assert again is out and info2 == {}                                      # signals already there: unchanged


def test_e_the_observed_table_comes_before_the_simulated_one():
    standings = [{"team": f"Club {k}", "position": k, "played": 12, "won": 12 - k, "drawn": 0, "lost": k,
                  "goals_for": 20 - k, "goals_against": 5 + k, "goal_difference": 15 - 2 * k, "points": 3 * (12 - k)}
                 for k in range(1, 13)]
    teams = [{"team": r["team"], "current": r["points"], "expected_final": 90 - r["position"],
              "final": {"p10": 80 - r["position"], "p90": 95 - r["position"]}, "title": 0.1} for r in standings]
    hist = [{"kind": "tool", "tool": "simulate_season", "args": {}, "result": {},
             "full": {"teams": teams, "standings": standings, "settings": {}}}]
    md = league_table.table_markdown(hist)
    assert md.index(league_table.OBSERVED_HEADER) < md.index(league_table.HEADER)
    assert "| 1 | Club 1 | 12 | 11 | 0 | 1 | 19 | 6 | +13 | 33 |" in md
    assert "after 72 matches" in md


# ---------------------------------------------------------------- F: the S&P 500 from 1871


def test_f_the_splice_checks_the_overlap(monkeypatch):
    shiller = [(f"{y}-{m:02d}", 100.0 + y - 2000 + m / 100) for y in range(2000, 2018) for m in range(1, 13)]
    monkeypatch.setattr(sp500_long, "shiller_monthly", lambda body: shiller)
    lines = ["observation_date,SP500"]
    for y in (2016, 2017, 2018):
        for m in range(1, 13):
            v = 100.0 + y - 2000 + m / 100
            lines += [f"{y}-{m:02d}-{d:02d},{v}" for d in range(1, 21)]
    lines += ["2018-12-03,."]
    body = "\n".join(lines).encode()
    out = sp500_long.build(lambda url: body if "fred" in url else b"xls", today="2018-12-05")
    assert out["splice"]["at"] == "2016-01-01" and out["splice"]["median_ratio"] == 1.0
    assert out["first"] == "2000-01-01" and out["last"] == "2018-12-01" or out["last"] == "2018-11-01"
    assert [r["source"] for r in out["series"]].index(sp500_long.FRED_URL) == 192
    monkeypatch.setattr(sp500_long, "shiller_monthly", lambda body: [(k, v * 1.5) for k, v in shiller])
    try:
        sp500_long.build(lambda url: body if "fred" in url else b"xls", today="2018-12-05")
        raise AssertionError("a splice of two different indices must be refused")
    except ValueError as exc:
        assert "not the same index" in str(exc)


def test_f_the_harness_assembles_the_long_series_for_an_sp500_goal():
    tools = {"official_series": object()}
    step = goal._official_series_step("Find the S&P 500 index from public sources and forecast it month by month over "
                                      "the next 2 years with a range.", [], tools)
    assert step["args"] == {"series": "sp500_monthly_long"}
    assert goal._official_series_step("Forecast the gold price over the next year", [], tools) is None


# ---------------------------------------------------------------- G: the horizon reaches the end of the span asked


def test_g_the_horizon_is_raised_to_two_years_from_today(monkeypatch):
    dates = [f"{2020 + k // 12}-{k % 12 + 1:02d}-01" for k in range(81)]          # monthly, ends 2026-09-01
    monkeypatch.setattr(report_tool, "run_dates", lambda args, name: dates)
    named = [("vn", [2.2] * 81)]
    args = {"horizon": 24, "goal": "forecast it month by month over the next 2 years with a range",
            "source": {"run_id": "x"}}
    raised, note = report_tool._horizon_to_request(args, named, today=dt.date(2026, 11, 29))
    # November 2026 to October 2028 is the span; from September 2026 that is 25 steps (October is missing).
    assert raised["horizon"] == 25 and note["asked"] == 24 and "2028-10" in note["why"]
    same, none = report_tool._horizon_to_request({**args, "horizon": 30}, named, today=dt.date(2026, 11, 29))
    assert same["horizon"] == 30 and none is None                            # never lowered
    quarterly = [f"{2020 + k // 4}-{3 * (k % 4) + 1:02d}-01" for k in range(27)]   # ends 2026-07-01 (Q3)
    monkeypatch.setattr(report_tool, "run_dates", lambda args, name: quarterly)
    q_args = {**args, "horizon": 8}
    q, q_note = report_tool._horizon_to_request(q_args, [("vn", [2.2] * 27)], today=dt.date(2026, 11, 29))
    assert (q["horizon"], q_note) == (8, None) or q["horizon"] == 9          # 9 only when 27 points can backtest it


# ---------------------------------------------------------------- a month named beside a range of a daily pack


def _daily_pack():
    days = [(dt.date(2027, 5, 27) + dt.timedelta(days=k)) for k in range(30)]              # 2027-05-27 to 2027-06-25
    return _pack([3700.0 + k for k in range(30)], [3067.0 - 2 * k for k in range(30)], [4567.0 + 4 * k for k in range(30)],
                 future=[d.isoformat() for d in days])


def test_a_range_at_the_day_it_names_is_not_rewritten_to_the_first_of_that_month():
    """GOLD (2026-12-23): "$3,009-$4,682 ... (to 25 June 2027)" was the pack's own last range. The date was read as "June 2027",
    that as 1 June, the range was rewritten to 1 June's, and the next check refused the answer for not giving the last one."""
    history = [_daily_pack()]
    for when in ("(to 25 June 2027)", "(to 2027-06-25)", "by June 2027"):
        answer = f"Gold is forecast in a 10-90% range of $3,009 to $4,683 per ounce over the period {when}."
        assert pq.check_answer_ranges(answer, history)["ok"], when
        assert pq.fix_named_ranges(answer, history) == answer


def test_a_wrong_range_for_a_month_of_a_daily_pack_becomes_that_months_last():
    history = [_daily_pack()]
    answer = "The 10-90% range is $3,300 to $4,300 by June 2027."
    assert not pq.check_answer_ranges(answer, history)["ok"]
    assert "3,009 to $4,683" in pq.fix_named_ranges(answer, history)
    assert not pq.check_answer_ranges("The 10-90% range is $3,009 to $4,683 by May 2027.", history)["ok"], "another month's range"


# Panel round 20270101-060717 (GOLD): the one failed check of the mission.
def test_d_a_banks_own_forecast_range_does_not_block():
    text = ("Ten major-bank forecasts for 2027 (published Oct to Dec 2026, per a summary) average ~$4,400 to 4,500 (range "
            "$4,100 to 5,000), above this forecast's range.")
    c = pq.check_answer_ranges(text, [GOLD_PACK])
    assert c is None or c["ok"] is True
