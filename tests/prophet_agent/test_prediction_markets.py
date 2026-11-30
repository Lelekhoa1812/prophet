"""prediction_markets: the tool reads a search answer, flags thin markets and cites the event page; the block and the auto step.
The market answer below is synthetic."""
import json

from prophet_agent.runtime import goal, market_block
import importlib
from datetime import date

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
