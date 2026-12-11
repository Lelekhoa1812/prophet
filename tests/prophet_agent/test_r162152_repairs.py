"""Round 20261211-162152 repairs."""
from __future__ import annotations

from tests.prophet_agent.test_audit_20261209_repairs import _kalshi_history


def test_a_step_cited_with_part_of_the_tool_name_is_traced():
    """GOLD e24cd65e: "Kalshi fed funds rate markets step 10" read "markets" as the tool, so the complement 0.315 of
    'Above 4.25%: 68.5%' was refused (live: 0.28 of 72.0%). A word that is part of the tool's name names it."""
    from prophet_agent.runtime import prediction_quality as pq
    base = {"name": "Fed funds rate at or below 4.25% after the Jan 2027 meeting", "probability": 0.315,
            "probability_source": "market",
            "evidence": "Kalshi fed funds rate markets step 10: Fed funds rate after Jan 2027 meeting?: Above 4.25%: 68.5%"}
    assert pq.check_market_probability(_kalshi_history(base))["ok"] is True
    other_tool = {**base, "evidence": "Kalshi fed funds rate research step 10: Above 4.25%: 68.5%"}
    assert pq.check_market_probability(_kalshi_history(other_tool))["ok"] is False   # "research" is not part of prediction_markets
    assert pq.check_market_probability(_kalshi_history({**base, "probability": 0.15}))["ok"] is False


def test_a_file_list_line_describing_a_simulations_output_is_not_invented_data():
    """EPL f860191a: "`out/series.json` — per-club simulation series" blocked the answer as a stand-in series."""
    from prophet_agent.runtime import contracts
    goal = "Research who can win the English Premier League in the 2026/27 season"
    line = "- `out/series.json` — per-club simulation series (points, position, probabilities over time)."
    assert contracts.check_answer_real_series(line, goal) is None
    assert contracts.check_answer_real_series("The forecast uses a simulation series in place of the real prices.", goal)["ok"] is False
