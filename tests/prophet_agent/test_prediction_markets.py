"""prediction_markets: the tool reads a search answer, flags thin markets and cites the event page; the block and the auto step.
The market answer below is synthetic."""
import json

from prophet_agent.runtime import goal, market_block
import importlib
from datetime import date


import pytest as _pytest_relabel


@_pytest_relabel.fixture(autouse=True)
def _legacy_relabel(monkeypatch):
    """These tests pin the relabel path, kept behind MARKET_LABEL_STRICT (owner decision 2026-12-09 turned it off)."""
    from prophet_agent.runtime import prediction_quality
    monkeypatch.setattr(prediction_quality, "MARKET_LABEL_STRICT", False)


pm = importlib.import_module("prophet_agent.tools.prediction_markets_tool")

DOC = {"events": [
    {"title": "RBA Decision in December", "slug": "rba-dec", "endDate": "2026-12-08T00:00:00Z", "volume": "123958", "active": True,
     "closed": False, "markets": [
        {"groupItemTitle": "No change", "question": "q1", "outcomes": json.dumps(["Yes", "No"]),
         "outcomePrices": json.dumps(["0.97", "0.03"]), "bestBid": 0.97, "bestAsk": 0.98, "volumeNum": 90000},
        {"groupItemTitle": "25 bps cut", "question": "q2", "outcomes": json.dumps(["Yes", "No"]),
         "outcomePrices": json.dumps(["0.02", "0.98"]), "bestBid": 0.0, "bestAsk": 0.3, "volumeNum": 900}]},
    {"title": "Old", "slug": "old", "endDate": "2025-01-01T00:00:00Z", "volume": "5", "markets": []},
    {"title": "Closed", "slug": "c", "endDate": "2027-01-01T00:00:00Z", "closed": True, "markets": []}]}


def _get(url):
    assert "gamma-api" in url and "q=RBA" in url
    return json.dumps(DOC).encode()


def test_the_tool_flags_thin_markets_and_cites_the_page():
    r = pm._run({"query": "RBA decision"}, "k", get=lambda u: _get(u.replace("RBA+decision", "RBA")), today=date(2026, 11, 30))
    assert r["found"] == 1
    e = r["events"][0]
    assert e["url"] == "https://polymarket.com/event/rba-dec" and e["markets"][0]["label"] == "No change"
    assert e["markets"][0]["thin"] is False and e["markets"][1]["thin"] is True       # low volume and a wide gap
    assert abs(e["markets"][0]["yes"] - 0.975) < 1e-9                                  # the mid of bid and ask
    assert "thin" in json.dumps(pm.observe(r)) and e["coherent"] is True


def test_the_block_lists_liquid_events_and_the_step_asks_once_per_query():
    r = pm._run({"query": "RBA decision"}, "k", get=lambda u: _get(u.replace("RBA+decision", "RBA")), today=date(2026, 11, 30))
    h = [{"kind": "tool", "tool": "prediction_markets", "args": {"query": "Reserve Bank of Australia decision"}, "full": r}]
    text = market_block.table_markdown(h)
    assert market_block.HEADER in text and "No change" in text and "97.5%" in text and "25 bps cut" not in text   # thin left out
    assert market_block.table_markdown([]) == ""
    tools = {"prediction_markets": object()}
    goal_text = "Find Australia's official interest rate (the Reserve Bank of Australia cash rate target) and forecast it over the next 5 years"
    assert goal._markets_step(goal_text, [], tools)["args"]["query"] == "Reserve Bank of Australia decision"
    assert goal._markets_step(goal_text, h, tools) is None
    assert goal._markets_step(goal_text, [], {}) is None


def test_a_liquid_market_read_counts_as_a_market_benchmark():
    from prophet_agent.runtime import prediction_quality as pq
    ok = {"kind": "tool", "tool": "prediction_markets", "result": {"events": [{"coherent": True, "markets": [{"thin": False}]}]}}
    thin = {"kind": "tool", "tool": "prediction_markets", "result": {"events": [{"coherent": True, "markets": [{"thin": True}]}]}}
    assert pq._liquid_market_read([ok]) and not pq._liquid_market_read([thin]) and not pq._liquid_market_read([])


def test_a_liquid_market_read_is_found_in_the_compact_stored_result_and_in_the_raw_one():
    """Round 20261203-004721 (EPL): Polymarket's title market (volume 27 million, outcomes summing to 1.012) did not count as a
    benchmark because the stored result is the compact form ("Arsenal: 74.5%"), not the raw one the read looked at."""
    from prophet_agent.runtime import prediction_quality as pq
    compact = {"kind": "tool", "tool": "prediction_markets",
               "result": {"events": [{"title": "EPL: 2027 Champion", "volume": 27093586, "outcomes_sum": 1.012,
                                      "markets": ["Arsenal: 74.5%", "Liverpool: 13.2%"]}]}}
    thin = {"kind": "tool", "tool": "prediction_markets",
            "result": {"events": [{"title": "x", "volume": 12, "outcomes_sum": 1.0, "markets": ["Arsenal: 74.5% (thin)"]}]}}
    incoherent = {"kind": "tool", "tool": "prediction_markets",
                  "result": {"events": [{"title": "x", "volume": 9e6, "outcomes_sum": 1.6, "markets": ["Arsenal: 74.5%"]}]}}
    raw = {"kind": "tool", "tool": "prediction_markets", "result": {"events": []},
           "full": {"events": [{"coherent": True, "markets": [{"thin": False, "label": "Arsenal", "yes": 0.745}]}]}}
    assert pq._liquid_market_read([compact]) and pq._liquid_market_read([raw])
    assert not pq._liquid_market_read([thin]) and not pq._liquid_market_read([incoherent])


def test_a_market_price_for_a_team_is_not_read_as_its_simulated_probability():
    from prophet_agent.runtime import contracts
    sim = {"kind": "tool", "tool": "simulate_season", "result": {"teams": [{"team": "Arsenal", "title": 0.755, "top_places": 0.99}]},
           "full": {"teams": [{"team": "Arsenal", "title": 0.755, "top_places": 0.99}]}}
    market_line = "The prediction market prices Arsenal at 73.5% to win the title probability, close to the model."
    assert contracts._team_probabilities(market_line, [sim]) == []
    wrong = "Arsenal title probability is 73.5%."
    assert contracts._team_probabilities(wrong, [sim])


def _market_history():
    ev = {"title": "EPL: 2027 Champion", "url": "https://polymarket.com/event/x", "coherent": True,
          "markets": [{"label": "Arsenal", "yes": 0.735, "thin": False}, {"label": "Liverpool", "yes": 0.132, "thin": False},
                      {"label": "Manchester City", "yes": 0.05, "thin": False}]}
    return [{"kind": "tool", "tool": "prediction_markets", "result": {"events": [ev]}, "full": {"as_of": "2026-11-30", "events": [ev]}}]


def test_a_misquoted_market_price_is_blocked():
    from prophet_agent.runtime import contracts
    hist = _market_history()
    wrong = "Polymarket implies Arsenal 73.5%, Liverpool 14.8%, Man City 7.6%."
    out = contracts._market_quotes(wrong, hist)
    assert out and "Liverpool" in out[0]["detail"] and "13.2%" in out[0]["detail"]
    right = "Polymarket implies Arsenal 73.5%, Liverpool 13.2%, Man City 5.0%."
    assert contracts._market_quotes(right, hist) == []


def test_the_models_own_figure_beside_a_market_price_is_not_read_as_the_markets():
    from prophet_agent.runtime import contracts
    hist = _market_history()
    mixed = "Polymarket prices Arsenal at 73.5% while the simulation gives Liverpool 6.8%."
    assert contracts._market_quotes(mixed, hist) == []
    assert contracts._market_quotes("The simulation gives Liverpool 6.8%.", hist) == []


def test_a_market_sentence_with_no_stored_price_is_blocked():
    """Round 20261130-221938 (SPX): '~20-25%' stood above a block whose price was 2.8%."""
    from prophet_agent.runtime import contracts
    ev = {"title": "US recession by end of 2026?", "url": "https://polymarket.com/event/r", "coherent": True,
          "markets": [{"label": "US recession by end of 2026?", "yes": 0.028, "thin": False}]}
    hist = [{"kind": "tool", "tool": "prediction_markets", "result": {"events": [ev]}, "full": {"as_of": "d", "events": [ev]}}]
    bad = "Prediction markets price a US recession by end-2026 at ~20-25%, broadly consistent with the forecast."
    assert contracts._market_quotes(bad, hist)
    ok = "Prediction markets price a US recession by end-2026 at 2.8%, consistent with the 10.9% model probability."
    assert contracts._market_quotes(ok, hist) == []
    words = "Prediction markets see a recession as unlikely, which agrees with the forecast."
    assert contracts._market_quotes(words, hist) == []


def test_fed_rate_threshold_quote_must_match_its_own_event_outcome():
    """A price for a different threshold in the same event cannot support this rate outcome."""
    from prophet_agent.runtime import contracts

    event = {"title": "Fed funds rate after Jan 2027 meeting?", "url": "https://kalshi.com/event/KXFED-27JAN",
             "ends": "2027-01-27", "coherent": True, "markets": [
                 {"label": "Above 3.75%", "yes": 0.965, "thin": False},
                 {"label": "Above 4.25%", "yes": 0.62, "thin": False},
             ]}
    hist = [{"kind": "tool", "tool": "prediction_markets", "result": {"as_of": "2026-12-06", "events": [event]}}]

    wrong = ("Higher for longer is a 35% judgement scenario — as of Dec 6, 2026, Kalshi shows a 62% chance of fed funds above "
             "3.75% after the Jan 2027 meeting.")
    assert [c["name"] for c in contracts.check_answer(wrong, hist)].count("answer_market_price") == 1
    fixed = contracts.fix_market_quotes(wrong, hist)
    assert "96.5% chance of fed funds above 3.75%" in fixed
    assert "35% judgement" in fixed
    assert contracts._market_quotes(fixed, hist) == []

    assert contracts._market_quotes(
        "As of Dec 6, 2026, Kalshi shows a 96.5% chance of fed funds above 3.75% after the Jan 2027 meeting.", hist) == []
    assert contracts._market_quotes(
        "Kalshi shows a 62% chance of fed funds above 4.25% after the Jan 2027 meeting.", hist) == []
    assert [c["name"] for c in contracts.check_answer(
        "Kalshi shows a 96.5% chance of fed funds above 3.75% after the Mar 2027 meeting.", hist)].count("answer_market_price") == 1


def test_spx_bin_prices_must_match_their_own_year_end_market_rows_and_can_be_repaired():
    """A coincident percentage from another market cannot validate an S&P price bin."""
    from prophet_agent.runtime import contracts

    spx = {"title": "S&P close price end of 2026?", "url": "https://kalshi.com/markets/kxinxy#2026",
           "ends": "2026-12-31", "coherent": True, "markets": [
               {"label": "7,400 to 7,599.99", "yes": 0.255, "thin": False},
               {"label": "7,600 to 7,799.99", "yes": 0.155, "thin": False},
               {"label": "7,800 to 7,999.99", "yes": 0.055, "thin": False},
           ]}
    unrelated = {"title": "Unrelated contract", "url": "https://kalshi.com/markets/other",
                 "markets": [{"label": "Outcome A", "yes": 0.221, "thin": False},
                             {"label": "Outcome B", "yes": 0.187, "thin": False}]}
    hist = [{"kind": "tool", "tool": "prediction_markets",
             "result": {"as_of": "2026-12-06", "events": [spx, unrelated]}}]
    wrong = ("Prediction markets (Kalshi, 2026-12-06): S&P 500 year-end 2026 bins "
             "7,400–7,599 (25.5%), 7,600–7,799 (22.1%), 7,800–7,999 (18.7%).")

    assert [c["name"] for c in contracts.check_answer(wrong, hist)].count("answer_market_price") == 1
    fixed = contracts.fix_market_quotes(wrong, hist)
    assert "7,600–7,799 (15.5%)" in fixed and "7,800–7,999 (5.5%)" in fixed
    assert contracts._market_quotes(fixed, hist) == []
    right = ("Prediction markets (Kalshi, 2026-12-06): S&P 500 year-end 2026 bins "
             "7,400–7,599 (25.5%), 7,600–7,799 (15.5%), 7,800–7,999 (5.5%).")
    assert contracts._market_quotes(right, hist) == []


def _km(ticker, label, bid, ask, vol, close="2026-12-09T18:55:00Z"):
    return {"ticker": ticker, "yes_sub_title": label, "yes_bid_dollars": str(bid), "yes_ask_dollars": str(ask),
            "last_price_dollars": str(ask), "volume_fp": str(vol), "status": "active", "expected_expiration_time": close,
            "close_time": close, "title": "t"}


KALSHI_DOC = {"events": [
    {"event_ticker": "KXFED-26DEC", "title": "Fed funds rate after Dec 2026 meeting?", "mutually_exclusive": False, "markets": [
        _km("a", "Above 3.75%", 0.98, 1.0, 128611), _km("b", "Above 4.00%", 0.95, 0.96, 627937),
        _km("c", "Above 4.25%", 0.03, 0.04, 692935), _km("d", "Above 5.00%", 0.0, 0.01, 4057)]},
    {"event_ticker": "KXFED-27JAN", "title": "Fed funds rate after Jan 2027 meeting?", "mutually_exclusive": False, "markets": [
        _km("e", "Above 4.00%", 0.90, 0.92, 90000, "2027-01-27T18:55:00Z")]}]}


def test_kalshi_events_are_cumulative_dated_and_carry_their_own_address():
    seen = []
    r = pm._run({"query": "Fed funds rate", "venue": "kalshi"}, "k", get=lambda u: seen.append(u) or json.dumps(KALSHI_DOC).encode(),
                today=date(2026, 11, 30))
    assert "series_ticker=KXFED" in seen[0] and "with_nested_markets=true" in seen[0]
    first, second = r["events"]
    assert first["ends"] == "2026-12-09" and second["ends"] == "2027-01-27"
    assert first["url"] != second["url"] and first["url"].endswith("#KXFED-26DEC")
    labels = [m["label"] for m in first["markets"]]
    assert "Above 4.00%" in labels and "Above 5.00%" not in labels, "contracts at 0 or 1 say nothing about the spread"
    top = next(m for m in first["markets"] if m["label"] == "Above 4.00%")
    assert top["yes"] == 0.955 and not top["thin"]
    assert first["coherent"] is True


def test_a_kalshi_topic_must_be_known_and_a_market_step_asks_each_venue_once():
    import pytest
    from prophet_agent.runtime.runner import ArgumentRejected
    with pytest.raises(ArgumentRejected):
        pm._run({"query": "weather", "venue": "kalshi"}, "k", get=lambda u: b"{}")
    tools = {"prediction_markets": object()}
    goal_text = "Forecast the S&P 500 monthly for the next 24 months"
    h = []
    asked = []
    for _ in range(8):
        step = goal._markets_step(goal_text, h, tools)
        if step is None:
            break
        asked.append((step["args"]["query"], step["args"].get("venue", "polymarket")))
        h.append({"kind": "tool", "tool": "prediction_markets", "args": step["args"], "result": {"events": []}})
    assert ("fed funds rate", "kalshi") in asked and ("s&p 500 year end", "kalshi") in asked
    assert len(asked) == len(set(asked))


def test_bracket_prices_give_an_implied_range_set_beside_the_forecast():
    bins = [("7,000 to 7,199.99", 0.10), ("7,200 to 7,399.99", 0.20), ("7,400 to 7,599.99", 0.30),
            ("7,600 to 7,799.99", 0.20), ("7,800 to 7,999.99", 0.10), ("8,000 to 8,199.99", 0.10)]
    mk = [{"label": a, "yes": b, "thin": False} for a, b in bins]
    q = market_block.implied_quantiles(mk)
    assert 7100 < q[0.1] < 7300 and 7400 < q[0.5] < 7600 and 7800 < q[0.9] < 8100
    assert market_block.implied_quantiles(mk[:3]) is None, "three brackets are not a distribution"
    ev = {"title": "S&P close price end of 2026?", "url": "https://kalshi.com/markets/kxinxy#X", "ends": "2026-12-31",
          "coherent": True, "markets": mk, "volume": 5000}
    pack = {"kind": "tool", "tool": "scenario_forecast", "result": {"table": [
        {"date": "2026-12-01", "median": 7384.0, "q10": 6604.0, "q90": 7780.0}]}}
    market_call = {"kind": "tool", "tool": "prediction_markets", "result": {"events": [ev]},
                   "full": {"as_of": "2026-11-30", "events": [ev]}}
    line = market_block.index_comparison([pack, market_call])
    assert "2026-12" in line and "7,384" in line and "6,604" in line and "closing price" in line
    assert market_block.index_comparison([market_call]) == ""
    assert line in market_block.table_markdown([pack, market_call])


def _scenario_history(p):
    args = {"pack": "a" * 32, "scenarios": [
        {"name": "RBA holds", "probability": 0.6, "probability_source": "judgement", "evidence": "prediction_markets step 3"},
        {"name": "US recession", "probability": p, "probability_source": "model", "evidence": "recession_probability step 2"}]}
    return [{"kind": "tool", "tool": "recession_probability", "result": {"usable": True, "probability": 0.109}},
            {"kind": "tool", "tool": "scenario_forecast", "args": args, "result": {"table": []}}]


def test_a_model_probability_the_lead_retyped_is_set_to_the_models_own():
    """Round 20261130-232113 (AUUNEMP): 0.15 for a scenario citing a call that returned 0.109 ended the mission partial."""
    from prophet_agent.runtime import prediction_quality as pq
    h = _scenario_history(0.15)
    fixed = pq.model_probability_fix(h)
    assert fixed and [x["probability"] for x in fixed["scenarios"]] == [0.6, 0.109] and fixed["pack"] == "a" * 32
    assert pq.model_probability_fix(_scenario_history(0.11)) is None, "within 0.02 of the model: nothing to fix"
    h.append({"kind": "tool", "tool": "scenario_forecast", "args": fixed, "result": {"table": []}})
    assert pq.model_probability_fix(h) is None, "the newest call already holds the fix"


def test_the_harness_sets_the_model_probability_before_the_lead_can_finish():
    from prophet_agent.runtime.goal import _harness_plan
    inspected = {"kind": "tool", "tool": "inspect_data", "args": {}, "result": {"file": "a.csv", "profile": {"columns": [
        {"kind": "time", "name": "date", "duplicate_timestamps": 0}, {"kind": "number", "name": "v"}]}}}
    h = [inspected, *_scenario_history(0.15)]
    tools = {"scenario_forecast": object()}
    step = _harness_plan("Forecast a thing", h, tools)
    assert step and step["tool"] == "scenario_forecast" and step["args"]["scenarios"][1]["probability"] == 0.109
    assert _harness_plan("Forecast a thing", [inspected, *_scenario_history(0.11)], tools) is None


def test_a_winner_event_names_where_the_simulation_and_the_market_differ_most():
    ev = {"title": "EPL: 2027 Champion", "url": "https://polymarket.com/event/x", "coherent": True, "ends": "2027-06-15",
          "volume": 27000000, "markets": [{"label": "Arsenal", "yes": 0.735, "thin": False},
                                          {"label": "Liverpool", "yes": 0.132, "thin": False},
                                          {"label": "Manchester City", "yes": 0.05, "thin": False}]}
    sim = {"kind": "tool", "tool": "simulate_season", "result": {"teams": []},
           "full": {"teams": [{"team": "Arsenal", "title": 0.742}, {"team": "Liverpool", "title": 0.079},
                              {"team": "Man City", "title": 0.14}]}}
    call = {"kind": "tool", "tool": "prediction_markets", "result": {"events": [ev]}, "full": {"as_of": "2026-11-30", "events": [ev]}}
    text = market_block.table_markdown([sim, call])
    assert "differ most on: Manchester City (simulation 14.0%, market 5.0%)" in text, text
    assert "Arsenal (simulation" not in text


def test_a_clubs_long_name_is_read_against_that_club_not_the_last_one_named():
    """Round 20261201-000122 (EPL): 'Manchester City - title 14.0%' was read against Arsenal."""
    from prophet_agent.runtime import contracts
    full = {"teams": [{"team": "Arsenal", "title": 0.742}, {"team": "Man City", "title": 0.14, "top_places": 0.897}]}
    sim = {"kind": "tool", "tool": "simulate_season", "result": full, "full": full}
    text = "Arsenal title 74.2%.\n- **Manchester City** - median 73 pts; title 14.0%; top-four 89.7%"
    assert contracts._team_probabilities(text, [sim]) == []
    wrong = "Arsenal title 74.2%.\n- **Manchester City** - median 73 pts; title 19.0%"
    assert contracts._team_probabilities(wrong, [sim])


def test_a_sentence_saying_the_figures_are_judgement_not_market_is_not_a_market_claim():
    from prophet_agent.runtime import contracts
    hist = _market_history()
    text = "The scenario probabilities are judgement, not market prices: Persistent inflation 25%."
    assert contracts._market_quotes(text, hist) == []


def test_a_read_on_date_after_the_run_date_is_untraced():
    """Round 20261130-232113 (EPL): "Polymarket ... as of 2026-12-30" in an answer written on 2026-11-30."""
    from prophet_agent.runtime import grounding
    text = "Polymarket prices Arsenal at 31% as of 2026-12-30. Retrieved on 2026-11-30."
    assert grounding.untraced_dates(text, [], "g", "2026-11-30") == ["2026-12-30"]
    assert grounding.untraced_dates(text, [], "g") == []
    assert grounding.untraced_dates("Read as of 2026-11-30.", [], "g", "2026-11-30") == []


def test_a_method_line_naming_market_implied_paths_is_not_a_market_claim():
    """Round 20261201-005358 (AURATE): the forecast centre's method line was read as a market price."""
    from prophet_agent.runtime import contracts
    hist = [{"kind": "tool", "tool": "prediction_markets", "result": {"events": []}}]
    text = ("- **Forecast centre (2031-11-30):** 4.98% - weighted blend of TimesFM, simple rules, market-implied paths and "
            "structural models.")
    assert contracts._MARKET_WORDS.search(text) is None
    assert contracts._MARKET_WORDS.search("The market-implied probability of a cut is 40%.")
    assert [c for c in contracts.check_answer(text, hist) if c["name"] == "answer_market_price"] == []


def test_a_market_probability_one_thousandth_off_the_stored_price_is_a_rounding_slip():
    """Round 20261201-005358 (AUUNEMP): 0.023 typed for a stored price of 0.022."""
    from prophet_agent.runtime import prediction_quality as pq
    priced = {"kind": "tool", "tool": "prediction_markets", "args": {}, "result": {"events": [{
        "title": "Reserve Bank of Australia Decision in February 2027", "markets": [
        {"label": "25 bps increase", "question": "Reserve Bank raises by 25 bps in February 2027", "yes": 0.022,
         "bid": 0.015, "ask": 0.029, "thin": False}]}]}}

    def scenario(p):
        return {"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": [
            {"name": "RBA hikes 25bp at February 2027 meeting", "evidence": "prediction_markets step 1", "probability": p,
             "probability_source": "market", "shift_pct": 8}]}, "result": {"ok": True}}
    assert pq.check_market_probability([priced, scenario(0.023)])["ok"] is True
    assert pq.check_market_probability([priced, scenario(0.06)])["ok"] is False


def _polymarket_history():
    return [{"kind": "tool", "tool": "prediction_markets", "args": {}, "result": {"as_of": "2026-12-01", "events": [
        {"title": "EPL champion", "url": "https://polymarket.com/event/epl", "exclusive": True, "coherent": True, "markets": [
            {"label": "Arsenal", "yes": 0.735, "thin": False, "volume": 1e6},
            {"label": "Liverpool", "yes": 0.132, "thin": False, "volume": 1e6},
            {"label": "Manchester City", "yes": 0.05, "thin": False, "volume": 1e6}]}]}}]


def test_a_clause_about_the_simulation_after_the_market_clause_is_not_read_as_market_prices():
    """Round 20261201-014432 (EPL): the simulation's 16.5% for City was read as a market price."""
    from prophet_agent.runtime import contracts
    text = ("The prediction markets (Polymarket, 2026-12-01) give Arsenal a 73.5% title chance, Liverpool 13.2%, Manchester City "
            "5.0%; the simulation's title probabilities (Arsenal 74.7%, Liverpool 6.6%, Manchester City 16.5%) are broadly aligned.")
    assert [c for c in contracts.check_answer(text, _polymarket_history()) if c["name"] == "answer_market_price"] == []
    wrong = text.replace("Manchester City 5.0%", "Manchester City 9.0%")
    assert [c for c in contracts.check_answer(wrong, _polymarket_history()) if c["name"] == "answer_market_price"]


def test_model_versus_market_sentence_checks_the_market_figure_not_the_model_figure():
    """Round 20261206-080235 (EPL): the model's 19.6% for City was read as a market price beside the correct 8.1% quote."""
    from prophet_agent.runtime import contracts

    event = {"title": "EPL: 2027 Champion", "url": "https://polymarket.com/event/epl", "coherent": True,
             "markets": [{"label": "Manchester City", "yes": 0.081, "thin": False},
                         {"label": "Arsenal", "yes": 0.735, "thin": False}]}
    history = [{"kind": "tool", "tool": "prediction_markets", "result": {"events": [event]},
                "full": {"as_of": "2026-12-06", "events": [event]}}]
    sim = {"teams": [{"team": "Man City", "title": 0.196, "top_places": 0.933}]}
    history.append({"kind": "tool", "tool": "simulate_season", "result": sim, "full": sim})
    correct = ("Market outright prices (Polymarket): model gives Man City 19.6% vs. market 8.1%; "
               "no market prices read for top-four or relegation.")
    wrong = correct.replace("market 8.1%", "market 9.0%")

    assert [c for c in contracts.check_answer(correct, history) if c["name"] == "answer_market_price"] == []
    failures = [c for c in contracts.check_answer(wrong, history) if c["name"] == "answer_market_price"]
    assert failures and "9.0%" in failures[0]["detail"] and "8.1%" in failures[0]["detail"]
    fixed = contracts.fix_market_quotes(wrong, history)
    assert "model gives Man City 19.6%" in fixed and "market 8.1%" in fixed
    assert [c for c in contracts.check_answer(fixed, history) if c["name"] == "answer_market_price"] == []
    wrong_model = correct.replace("model gives Man City 19.6%", "model gives Man City 23.0%")
    assert [c for c in contracts.check_answer(wrong_model, history) if c["name"] == "answer_team_probability"]


def test_an_outside_context_quote_is_not_a_market_claim():
    """Round 20261201-014432 (AURATE): a quoted rate-watch page, with its own site and date, was read as a market price."""
    from prophet_agent.runtime import contracts
    text = ('- **RBA Rate Watch (rbaratewatch.com, 27 Nov 2026):** "Markets currently expect the cash rate to finish 2026 broadly '
            'unchanged at around 4.35%"')
    assert [c for c in contracts.check_answer(text, _polymarket_history()) if c["name"] == "answer_market_price"] == []


def test_an_untraced_market_probability_is_relabelled_a_judgement_by_the_harness():
    """Round 20261201-024556 (SPX): 25% labelled 'market' with no page behind it ended the mission partial."""
    from prophet_agent.runtime import prediction_quality as pq
    from prophet_agent.runtime.goal import _harness_plan
    inspected = {"kind": "tool", "tool": "inspect_data", "args": {}, "result": {"file": "a.csv", "profile": {"columns": [
        {"kind": "time", "name": "date", "duplicate_timestamps": 0}, {"kind": "number", "name": "v"}]}}}
    args = {"pack": "a" * 32, "scenarios": [
        {"name": "Fed cuts", "probability": 0.25, "probability_source": "market", "evidence": "web_research step 4"},
        {"name": "Tariffs", "probability": 0.1, "probability_source": "judgement", "evidence": "web_research step 4"}]}
    h = [inspected, {"kind": "tool", "tool": "scenario_forecast", "args": args, "result": {"table": []}}]
    fixed = pq.market_source_fix(h)
    assert fixed and [x["probability_source"] for x in fixed["scenarios"]] == ["judgement", "judgement"]
    assert [x["probability"] for x in fixed["scenarios"]] == [0.25, 0.1]
    step = _harness_plan("Forecast a thing", h, {"scenario_forecast": object()})
    assert step and step["auto"] == "scenario-market-source"
    h.append({"kind": "tool", "tool": "scenario_forecast", "args": fixed, "result": {"table": []}})
    assert pq.market_source_fix(h) is None


def test_a_market_implied_volatility_range_is_not_a_market_price_claim():
    """Round 20261201-024556 (SPX): "Market-implied range (VIX, as of 2026-11-27): 6,900 to 7,900 (68%)" was read as a price."""
    from prophet_agent.runtime import contracts
    assert contracts._MARKET_WORDS.search("Market-implied range (VIX, as of 2026-11-27): 1-month 68% band") is None
    assert contracts._MARKET_WORDS.search("a market-implied 20% chance of a cut")
    assert contracts._MARKET_WORDS.search("The market-implied probability of a cut is 40%.")


def test_a_wrong_market_price_for_an_outcome_is_replaced_by_the_stored_price():
    """Round 20261201-053012 (EPL): Liverpool typed at 8.1% where the stored price is 13.2%."""
    from prophet_agent.runtime import contracts
    text = ("The prediction-market prices (Polymarket, 2026-12-01) show Arsenal at 73.5%, Manchester City at 5.0% and Liverpool at "
            "8.1% for the title; the simulation gives Liverpool 6.6%.\n")
    hist = _polymarket_history()
    assert [c["name"] for c in contracts.check_answer(text, hist)] .count("answer_market_price") == 1
    fixed = contracts.fix_market_quotes(text, hist)
    assert "Liverpool at 13.2%" in fixed and "Liverpool 6.6%" in fixed and "Arsenal at 73.5%" in fixed
    assert [c for c in contracts.check_answer(fixed, hist) if c["name"] == "answer_market_price"] == []


def test_the_mechanical_fixes_include_the_market_price_replacement():
    from prophet_agent.runtime import contracts
    from prophet_agent.runtime.goal import MECHANICAL_FIXES, _mechanical_fixes
    assert "answer_market_price" in MECHANICAL_FIXES
    hist = _polymarket_history()
    text = "Polymarket shows Liverpool at 8.1% for the title.\n"
    claims = [c for c in contracts.check_answer(text, hist) if c["name"] == "answer_market_price"]
    assert claims and "13.2%" in _mechanical_fixes(text, hist, claims)


def test_three_false_positives_of_round_064721_are_not_market_claims():
    from prophet_agent.runtime import contracts
    hist = _polymarket_history()
    dec = {"kind": "tool", "tool": "prediction_markets", "args": {}, "result": {"as_of": "2026-12-01", "events": [
        {"title": "RBA December", "url": "https://polymarket.com/event/rba-dec", "exclusive": True, "coherent": True, "markets": [
            {"label": "No change", "yes": 0.979, "thin": False, "volume": 1e5}]},
        {"title": "RBA February", "url": "https://polymarket.com/event/rba-feb", "exclusive": True, "coherent": True, "markets": [
            {"label": "No Change", "yes": 0.735, "thin": False, "volume": 1e5}]}]}}
    rba = 'The prediction markets price a 97.9% chance of no change at the 8 December meeting.'
    assert [c for c in contracts.check_answer("No change: 97.9%, Polymarket.\n" + rba, [dec]) if c["name"] == "answer_market_price"] == []
    driver = ("Only US recession probability (NFCI, 10.9%) and RBA meeting probabilities (prediction markets) were retained as "
              "scenario drivers.")
    assert [c for c in contracts.check_answer(driver, [dec]) if c["name"] == "answer_market_price"] == []
    vs = ("Outright odds from Polymarket were supplied; the model's top-four probabilities for Man City (92% vs 5% market) and "
          "Liverpool (81% vs 13% market) imply the market prices more uncertainty.")
    assert [c for c in contracts.check_answer(vs, hist) if c["name"] == "answer_market_price"] == []
    wrong = "Polymarket shows Arsenal at 73.5%, Manchester City at 9.0% for the title."
    assert [c for c in contracts.check_answer(wrong, hist) if c["name"] == "answer_market_price"]


def test_a_recession_scenario_labelled_model_is_set_to_the_models_probability_without_a_citation():
    """Round 20261201-064721 (VNUNEMP): 0.15 labelled 'model' with evidence naming a Fed projection, not the call."""
    from prophet_agent.runtime import prediction_quality as pq
    args = {"pack": "a" * 32, "scenarios": [
        {"name": "Global recession (US-led)", "probability": 0.15, "probability_source": "model",
         "evidence": "sub-agent a11, Fed SEP Sep 2026 median path"}]}
    h = [{"kind": "tool", "tool": "recession_probability", "result": {"usable": True, "probability": 0.109}},
         {"kind": "tool", "tool": "scenario_forecast", "args": args, "result": {"table": []}}]
    fixed = pq.model_probability_fix(h)
    assert fixed and fixed["scenarios"][0]["probability"] == 0.109


def test_a_line_about_all_other_clubs_after_a_blank_line_is_not_read_against_the_last_club():
    """Round 20261201-073737 (EPL): "All other clubs have <1% title probability." was read against Brighton."""
    from prophet_agent.runtime import contracts
    full = {"teams": [{"team": "Arsenal", "title": 0.742}, {"team": "Brighton", "title": 0.021, "top_places": 0.516}]}
    sim = {"kind": "tool", "tool": "simulate_season", "result": full, "full": full}
    text = ("- **Brighton** - 2% title probability; expected 64 points\n\n"
            "All other clubs have <1% title probability. The simulation also gives relegation probabilities.")
    assert contracts._team_probabilities(text, [sim]) == []
    assert contracts._team_probabilities("- **Brighton** - 9% title probability\n", [sim])


def test_a_market_word_after_the_turn_does_not_make_the_figures_before_it_market_prices():
    # Round 20261201-105237 (GOLD): implied volatility in the first clause, "options market prices" only after the semicolon.
    from prophet_agent.runtime import contracts
    row = ("| Risk appetite | GVZ implied vol 31.78% (2026-11-27); 1-mo implied range $3,670–$4,591 | **Adopted** – options "
           "market prices wide uncertainty; equity drawdowns could drive haven flows. |")
    assert contracts._market_sentence_percents(row, {"Yes": [0.5]}) == []
    assert contracts._market_sentence_percents("Prediction markets price a cut at 30%.", {"Yes": [0.5]})


def test_a_fed_threshold_with_no_liquid_market_loses_its_figure_instead_of_blocking_the_answer():
    """Panel round 20261206-194609 (GOLD): '96% probability of Fed funds above 4% by Jan 2027 (thin volume)' stood where the only
    market at that threshold was thin; two composer rewrites kept the number and the answer ended partial."""
    from prophet_agent.runtime import contracts

    event = {"title": "Fed funds rate after Jan 2027 meeting?", "url": "https://kalshi.com/event/KXFED-27JAN",
             "ends": "2027-01-27", "coherent": True, "markets": [
                 {"label": "Above 4.00%", "yes": 0.96, "thin": True},
                 {"label": "Above 3.75%", "yes": 0.97, "thin": False}]}
    hist = [{"kind": "tool", "tool": "prediction_markets", "result": {"as_of": "2026-12-06", "events": [event]}}]
    text = ("**Markets view:** Kalshi shows a 96% probability of Fed funds above 4% by Jan 2027 (thin volume), "
            "while the forecast's recession probability is higher.")
    assert [c["name"] for c in contracts.check_answer(text, hist)].count("answer_market_price") == 1
    fixed = contracts.fix_market_quotes(text, hist)
    assert "96%" not in fixed and "no liquid market quotes this threshold" in fixed
    assert [c["name"] for c in contracts.check_answer(fixed, hist)].count("answer_market_price") == 0


def test_a_probability_bound_written_as_total_is_not_a_total_of_the_measure():
    from prophet_agent.runtime import grounding
    line = "The geopolitical escalation scenario (30%) was dropped to keep total ≤ 1."
    assert grounding.claimed_totals(line) == []
    assert grounding.claimed_totals("The total over the next 24 months is 118.2 points.") != []


def test_a_refused_market_label_that_is_a_complement_names_the_event_it_prices():
    """Rounds 194700, 221837 and 20261211-015003 (GOLD): "Fed pivot / rate cuts" at 0.255 was one minus 'Above 4.25%: 74.5%'."""
    from prophet_agent.runtime import prediction_quality as pq
    quotes = ["Recession in 2027?: Recession in 2027?: 28.5%", "Fed funds rate after Jan 2027 meeting?: Above 4.25%: 74.5%",
              "Fed funds rate after Mar 2027 meeting?: Above 4.50%: 46.0% (thin)"]
    hint = pq._complement_hint({"name": "Fed pivot / rate cuts", "probability": 0.255}, quotes)
    assert "one minus 'Above 4.25%: 74.5%'" in hint
    assert "Name the scenario 'Fed funds rate at or below 4.25% after the Jan 2027 meeting'" in hint
    assert pq._complement_hint({"name": "x", "probability": 0.54}, quotes) == ""        # a thin quote is not offered
    assert pq._complement_hint({"name": "x", "probability": 0.40}, quotes) == ""        # no stored price it complements
