"""Repairs from the audit of panel round 20261129-150148.

Every series, table and season here is synthetic and built in the test; no figure is an observed result.
"""
import datetime as dt

from prophet_agent.forecast.sports import Match
from prophet_agent.opendata import store
from prophet_agent.prompts import current
from prophet_agent.runtime import contracts, goal, grounding, league_table
from prophet_agent.runtime import prediction_quality as pq
from prophet_agent.tools import sports_tool


def _pack(point, q10, q90, last="2026-10-31", future=None, args=None):
    future = future or [f"2027-{k:02d}-28" for k in range(1, len(point) + 1)]
    fc = {"point": point, "quantiles": {"0.1": q10, "0.5": point, "0.9": q90}, "last_observed": {"date": last, "value": point[0]},
          "future_dates": future}
    return {"kind": "tool", "tool": "forecast_report", "args": args or {}, "result": {"ok": True}, "full": {"forecast": fc}}


# ---------------------------------------------------------------- A: a level is never given a total


def test_a_rate_is_a_level_by_its_series_name_or_its_goal():
    """AURATE: a pack titled "Forecast" with no inspect_data got an 80% range of the 60-step total of the cash rate."""
    titled = [{"kind": "tool", "tool": "forecast_report", "args": {"title": "Forecast"}, "result": {}}]
    assert contracts.measure_is_level(titled) is False
    named = [{"kind": "tool", "tool": "backtest_series", "args": {"source": {"name": "RBA_cash_rate_target"}}, "result": {}}]
    assert contracts.measure_is_level(named) is True
    goal_said = [{"kind": "tool", "tool": "forecast_report", "result": {},
                  "args": {"title": "Forecast", "goal": "Find Australia's official interest rate (the Reserve Bank of "
                                                         "Australia cash rate target) and forecast it over the next 5 years"}}]
    assert contracts.measure_is_level(goal_said) is True
    sales = [{"kind": "tool", "tool": "forecast_report", "result": {},
              "args": {"title": "Forecast", "goal": "Forecast our shop's monthly units sold", "source": {"name": "units"}}}]
    assert contracts.measure_is_level(sales) is False


# ---------------------------------------------------------------- B: the stated band


def test_b_a_bare_integer_does_not_stand_for_a_decimal_band_edge():
    """VNUNEMP: the pack ended at 2.173 to 2.343; "2.04% - 2.40%" passed because "2 windows" rounds to 2.173."""
    hist = [_pack([2.21] * 8, [2.19] * 7 + [2.173], [2.26] * 7 + [2.343])]
    wrong = ("A forecast for the next 8 quarters (2026-Q4 to 2028-Q3) gives an 80% range of 2.04 % - 2.40 %. "
             "The backtest covers only 2 windows.")
    assert pq.check_answer_band(wrong, hist)["ok"] is False
    fixed = pq.replace_band(wrong, hist)
    assert "(2026-Q4 to 2028-Q3)" in fixed                    # the date span is not taken for the range
    assert "2.17 % - 2.34 %" in fixed and pq.check_answer_band(fixed, hist)["ok"] is True
    assert pq._stated("about 2.2%", 2.173) and not pq._stated("2 windows", 2.173)
    named = "The 10-90% range at the last step is 2.04 to 2.40."
    assert "10-90% range" in pq.replace_band(named, hist) and "2.17 to 2.34" in pq.replace_band(named, hist)
    assert pq._stated("$4,326", 4325.6) and pq._stated("36", 35.84)


# ---------------------------------------------------------------- C: counts are not totals


def test_c_a_count_of_windows_or_months_is_not_a_total():
    """GOLD: "12 origins x 13-step horizons (156 forecast months total)" was read as a total of the gold price."""
    for text in ("- The backtest used 12 origins x 13-step horizons (156 forecast months total).",
                 "A total of 380 matches were simulated.", "In total, 27 quarterly observations were used."):
        assert grounding.claimed_totals(text) == [], text
    assert grounding.claimed_totals("The 20-day total is $1,644.")
    assert grounding.claimed_totals("Total sales over the horizon: 12,400 units.")


# ---------------------------------------------------------------- D: the market's own forecast


def _gvz():
    return {"kind": "tool", "tool": "market_benchmark", "args": {"kind": "gvz"}, "result": {
        "kind": "gvz", "as_of": "2026-11-25", "implied_vol_pct": 35.84, "long_run_median_pct": 17.52,
        "what": "CBOE Gold ETF Volatility Index", "source_url": "https://example.test/gvz.csv",
        "implied_range": [{"months": 6, "q10": 3201.5, "q90": 5263.4}, {"months": 12, "q10": 3029.2, "q90": 5562.9}]}}


def test_d_market_sentence_is_written_from_stored_figures():
    future = [f"2027-{k:02d}-28" for k in range(1, 13)] + ["2027-11-28"]
    hist = [_gvz(), _pack([4100.0] * 13, [3900.0] * 12 + [3680.0], [4300.0] * 12 + [5900.0], future=future)]
    answer = "Gold is forecast at 3,680 to 5,900 for November 2027 (80% range)."
    assert pq.check_market_stated(answer, hist)["ok"] is False
    fixed = pq.add_market_sentence(answer, hist)
    assert "35.84" in fixed and "3,029 to 5,563" in fixed and "narrower than the market's" in fixed
    assert pq.check_market_stated(fixed, hist)["ok"] is True
    assert "market_stated" in goal.MECHANICAL_FIXES
    rates = [{"kind": "tool", "tool": "market_benchmark", "args": {}, "result": {
        "kind": "au_cash_rate", "as_of": "2026-11-26", "implied_average": {"1m": 4.705, "3m": 4.72, "6m": 4.87},
        "target": {"date": "2026-11-26", "value": 4.85}, "source_url": "https://example.test/f1.csv"}},
        _pack([4.68, 4.7, 4.78, 4.8, 4.9, 4.96], [4.0] * 6, [5.5] * 6)]
    para = pq.market_sentence(rates)
    assert "4.705% over 1 month (forecast centre at month 1: 4.68%)" in para and "target of 4.85%" in para


# ---------------------------------------------------------------- E: the evaluator on rounding and the horizon


def test_e_evaluator_accepts_rounding_and_counts_the_horizon_from_today():
    text = " ".join(current("evaluator").text.split())
    assert "A rounded figure that rounds to the stored value is right" in text
    assert "it reaches the end of the period asked for, counted from today" in text


# ---------------------------------------------------------------- F: the cash rate's current month


def _f1_daily(rows):
    lines = ["F1 INTEREST RATES AND YIELDS - MONEY MARKET - DAILY", "Title,Cash Rate Target", "Series ID,FIRMMCRTD"]
    lines += [f"{d.strftime('%d-%b-%Y')},{v:.2f}" for d, v in rows]
    return ("\n".join(lines) + "\n").encode()


def _business_days(start, end, value_of):
    d, out = start, []
    while d <= end:
        if d.weekday() < 5:
            out.append((d, value_of(d)))
        d += dt.timedelta(days=1)
    return out


def test_f_months_after_the_monthly_table_come_from_the_daily_target():
    """AURATE: the monthly table ended at October (4.60) on 29 November; the target was raised to 4.85 on 4 November."""
    monthly = b"date,FIRMMCRT\n2026-08-31,4.35\n"
    rate = lambda d: 4.35 if d < dt.date(2026, 10, 1) else (4.60 if d < dt.date(2026, 11, 5) else 4.85)
    daily = _f1_daily(_business_days(dt.date(2026, 8, 1), dt.date(2026, 11, 26), rate))
    body, added = store.rba_months_from_daily(monthly, daily, "2026-11-29")
    rows = body.decode().splitlines()
    assert rows[-3:] == ["2026-09-30,4.35", "2026-10-31,4.60", "2026-11-30,4.81"]
    assert [a["date"] for a in added] == ["2026-09-30", "2026-10-31", "2026-11-30"]
    assert added[-1]["weekdays_carried"] == 2 and "does not meet twice in a month" in added[-1]["how"]
    # No decision yet this month: a meeting may still come, so the month is left for the RBA to publish.
    calm = _f1_daily(_business_days(dt.date(2026, 8, 1), dt.date(2026, 11, 26), lambda d: 4.35))
    body2, added2 = store.rba_months_from_daily(monthly, calm, "2026-11-29")
    assert [a["date"] for a in added2] == ["2026-09-30", "2026-10-31"] and body2.decode().splitlines()[-1] == "2026-10-31,4.35"
    # Nothing newer: unchanged.
    assert store.rba_months_from_daily(b"date,FIRMMCRT\n2026-11-30,4.85\n", daily, "2026-11-29") == (
        b"date,FIRMMCRT\n2026-11-30,4.85\n", [])


def test_f_an_unreadable_daily_table_leaves_the_monthly_table_as_published(monkeypatch):
    def boom(url):
        raise RuntimeError("HTTP 503")
    monkeypatch.setattr(store.fetch, "download", boom)
    body, prov = store._with_daily_months(b"date,FIRMMCRT\n2026-10-31,4.60\n", {"rba": {"series": {}}})
    assert body == b"date,FIRMMCRT\n2026-10-31,4.60\n" and "503" in prov["daily_months"]["error"]


# ---------------------------------------------------------------- G: outside context about something else


def test_g_stale_and_self_declared_irrelevant_outside_lines_are_left_out():
    """VNUNEMP: an ECB page of 2020 and a travel agent on Vietnam's seasons were the outside context of a labour forecast."""
    answer = ("Answer.\n\n**Outside context**\n"
              "- **ECB (ecb.europa.eu, 2020-01-08):** \"Monetary policy decisions are published at 14:15\" - no Vietnam-specific signal.\n"
              "- **Tripadeal (tripadeal.com.au, 2026-11-26):** \"weather depends on the season\" - not a labour market indicator.\n"
              "- **GSO (gso.gov.vn, 2026-10-06):** \"unemployment rate of 2.22 per cent in the third quarter\" - the latest release.\n"
              "\n**What this forecast does not know**\n- policy shocks\n")
    out, n = goal.drop_stale_outside(answer, "2026-11-29")
    # 2026-12-23: only the date decides. The travel line is dated inside the window, so the judge's kept line stays.
    assert n == 1 and "ECB" not in out and "Tripadeal" in out and "GSO" in out and "policy shocks" in out
    old = answer.replace("- no Vietnam-specific signal", "- a calendar")
    assert goal.drop_stale_outside(old, "2026-11-29")[1] == 1 and goal.drop_stale_outside(old, None)[1] == 0


# ---------------------------------------------------------------- H: the season table


def _season(n=12):
    teams = [f"Club {chr(65 + k)}" for k in range(n)]
    rows = [{"team": t, "current": 20 - k, "expected_final": 80.0 - 3 * k, "expected_position": k + 1.0,
             "final": {"p10": 70 - 3 * k, "median": 80 - 3 * k, "p90": 90 - 3 * k},
             "title": round(max(0.0, 0.4 - 0.05 * k), 3), "top_places": round(max(0.0, 0.9 - 0.1 * k), 3),
             "relegation": round(min(1.0, 0.02 * k), 3)} for k, t in enumerate(teams)]
    full = {"teams": rows, "settings": {"n_sims": 1000, "n_played": 60, "n_remaining": 72},
            "files": [{"path": "out/league_forecast.csv", "sha256": "x" * 64, "bytes": 10}]}
    return teams, {"kind": "tool", "tool": "simulate_season", "args": {}, "result": {"teams": {"rows": [rows[0]]}},
                   "full": full}


def test_h_every_team_reaches_the_composer_and_a_typed_team_table_gives_way():
    """EPL: the delivered table held one club; the composer typed ten with invented figures beside the appended table."""
    teams, obs = _season()
    shown = goal._delivered(obs)
    assert len(shown["teams"]) == 12 and shown["teams"][0].startswith("Club A: now 20, expected 80.0, 10-90 70 to 90")
    assert shown["files"] == ["out/league_forecast.csv"]
    assert "Club L" in goal._clip(goal._view(obs))
    typed = ("Club A are favourites.\n\n| Club | Pts | Top-4 |\n|---|---|---|\n| Club A | 80 | 62 % |\n| Club B | 77 | 58 % |\n"
             "| Club C | 74 | 49 % |\n\nMore text.")
    out = league_table.strip_team_tables(typed, [obs])
    assert "62 %" not in out and "More text." in out and "computed from the season simulation" in out
    assert contracts._team_probabilities(out, [obs]) == []
    small = "| Club A | 80 |\n| Club B | 77 |"
    assert league_table.strip_team_tables(small, [obs]) == small     # two rows are not a team table
    assert "answer_team_probability" in goal.MECHANICAL_FIXES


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


def test_h_a_football_call_without_history_reads_two_earlier_seasons_of_the_same_league():
    """EPL: the ratings were fitted on this season's 110 matches alone; two earlier seasons cut the measured error."""
    clubs = [f"Club {chr(65 + k)}" for k in range(10)]
    now = _round_robin(clubs, 2026, played=False)
    last = _round_robin(clubs[:8] + ["Old X", "Old Y"], 2025)
    older = _round_robin(clubs[:9] + ["Old Z"], 2024)
    asked = []

    def fetch(url):
        asked.append(url)
        if "/E0.csv" not in url:
            raise RuntimeError("HTTP 404")
        return _csv(last if "/2526/" in url else older)
    history, info = sports_tool._auto_history(now[:20], now[20:], fetch)
    assert info["league"] == "E0" and len(info["sources"]) == 2 and len(history) == len(last) + len(older)
    assert "football-data.co.uk" in info["note"] and asked[0].endswith("/2526/E0.csv")
    other = _round_robin([f"Team {k}" for k in range(10)], 2025)
    none, why = sports_tool._auto_history(now[:20], now[20:], lambda url: _csv(other))
    assert none is None and len(why["tried"]) == 4


def test_g_an_outside_item_dated_after_today_is_left_out():
    """Round 20261130-232113 (EPL): items dated 2026-12-19 to 2026-12-30 sat in an answer written on 2026-11-30."""
    answer = ("Answer.\n\n**Outside context**\n"
              "- **dailycannon.com (2026-12-30):** \"Arsenal set timeline for the injury absence\" - confirms the risk.\n"
              "- **Sky Sports (skysports.com, 2026-11-29):** \"Man City denied by a VAR decision in a draw\" - the draw is in the results.\n"
              "\n**What this forecast does not know**\n- policy shocks\n")
    out, n = goal.drop_stale_outside(answer, "2026-11-30")
    assert n == 1 and "dailycannon" not in out and "Sky Sports" in out
