"""Round 20261207-100906 (SPX, mission cf4f8621): replay of the stored failure. The driver table printed "Polymarket 66.5% (by Dec
2027)" for the Russia x Ukraine ceasefire contract. That price was stored by a sub-agent's prediction_markets call (step 22205719),
not by one of the lead's own calls, and the price check read only the lead's calls ("none of its percentages is a stored
prediction_markets price"). Prices below are the values stored in that mission's tool_calls rows."""
from prophet_agent.runtime import contracts, market_block

ROW = ("| Geopolitical | Russia/Ukraine conflict | Polymarket 66.5% (by Dec 2027) | Commodity volatility, sentiment | Down | "
       "Scenario shift –3% (market probability 0.6%) |")


def call(url, title, markets):
    return {"kind": "tool", "tool": "prediction_markets",
            "result": {"as_of": "2026-12-07", "events": [{"url": url, "title": title, "markets": markets}]}}


def lead_calls():
    return [call("https://kalshi.test/fed", "Fed funds rate after Jan 2027 meeting?",
                 [{"label": "Above 4.00%", "yes": 0.965, "bid": 0.93, "ask": 1.0, "thin": False},
                  {"label": "Above 4.25%", "yes": 0.605, "bid": 0.6, "ask": 0.61, "thin": False}]),
            call("https://kalshi.test/recession", "Recession in 2027?",
                 [{"label": "Recession in 2027?", "yes": 0.255, "bid": 0.25, "ask": 0.26, "thin": False}])]


def sub_call():
    return {"kind": "subagent", "agent_id": "a11", "evidence": [
        call("https://polymarket.test/russia-x-ukraine-ceasefire-agreement-by",
             "Russia x Ukraine ceasefire agreement by...?",
             [{"label": "December 31, 2027", "yes": 0.665, "bid": 0.66, "ask": 0.67, "thin": False},
              {"label": "June 30, 2027", "yes": 0.515, "bid": 0.51, "ask": 0.52, "thin": False}])]}


def test_a_subagents_stored_price_is_a_stored_price():
    history = lead_calls() + [sub_call()]
    assert not [c for c in contracts._market_quotes(ROW, history) if c.get("name") == "answer_market_price"]


def test_the_lead_alone_cannot_vouch_for_the_figure():
    # The same row with no call that stored 66.5 stays blocked: the pool widened, the standard did not.
    assert contracts._market_quotes(ROW, lead_calls())


def test_a_figure_no_call_stored_is_still_blocked():
    row = ROW.replace("66.5%", "71.0%")
    assert contracts._market_quotes(row, lead_calls() + [sub_call()])


def test_a_subagents_contract_labels_do_not_claim_other_lines():
    # Labels such as "Ukraine" or "US" (outcomes of other contracts) must not be read as the thing a later line names.
    other = {"kind": "subagent", "agent_id": "a12", "evidence": [
        call("https://polymarket.test/zelenskyy-putin", "Where will Zelenskyy and Putin meet next before 2027?",
             [{"label": "Ukraine", "yes": 0.0005, "thin": False}, {"label": "US", "yes": 0.0045, "thin": False}])]}
    history = lead_calls() + [sub_call(), other]
    assert not contracts._market_quotes(ROW, history)
    line = "Polymarket puts the US tariff track at 12% by 2027."
    assert bool(contracts._market_quotes(line, lead_calls() + [other])) == bool(contracts._market_quotes(line, lead_calls()))


def test_all_events_walks_subagent_evidence_without_dropping_a_second_snapshot():
    first = call("https://x.test/e", "E", [{"label": "A", "yes": 0.30}])
    second = {"kind": "subagent", "evidence": [call("https://x.test/e", "E", [{"label": "A", "yes": 0.34}])]}
    prices = [m["yes"] for _a, e in market_block.all_events([first, second]) for m in e["markets"]]
    assert sorted(prices) == [0.30, 0.34]
    assert len(market_block._events([first, second])) == 1      # the planner-facing view still keeps one row per address
