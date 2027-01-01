"""A forecast a sub-agent ran is a stored forecast, whichever agent's answer states its result.

Motivation vs Logic
Motivation (panel round 20270101-195714, GOLD): the lead made no forecast call; sub-agents ran TimesFM and built the packs. The
gate read the lead's calls only, said no forecast tool result was stored, and the mission ended partial.
Logic: the check asks whether any forecast is on record, at any depth of sub-agents. A failed call is no record.
(Owner, 1 January 2027: count them.)
"""
from __future__ import annotations

from prophet_agent.runtime import contracts

ANSWER = "The forecast horizon is 12 months (December 2026 to November 2027); the central forecast ends at 3,576."


def _call(tool, result=None, error=None):
    return {"kind": "tool", "tool": tool, "args": {"horizon": 12}, **({"error": error} if error else {"result": result})}


def _sub(*evidence):
    return {"kind": "subagent", "agent_id": "a24", "evidence": list(evidence)}


def _refused(history) -> bool:
    return any(c["name"] == "answer_forecast_stored" and not c["ok"] for c in contracts.check_answer(ANSWER, history))


def test_the_answer_used_here_states_a_forecast_result():
    assert _refused([])


def test_several_sub_agents_forecasts_count():
    """GOLD's case. With one forecasting sub-agent its pack already stood beside the report; with several it did not."""
    run = _call("timesfm_forecast", {"series_count": 3, "series": {}})
    assert not _refused([_sub(run), _sub(_call("forecast_report", {"forecast": {"horizon": 12, "point": [1.0] * 12}}))])


def test_a_pack_made_two_sub_agents_down_counts():
    assert not _refused([_sub(_sub(_call("forecast_report", {"forecast": {"horizon": 12, "point": [1.0] * 12}})))])


def test_a_sub_agents_season_simulation_counts():
    assert not _refused([_sub(_call("simulate_season", {"table": []}))])


def test_a_sub_agents_failed_forecast_does_not_count():
    assert _refused([_sub(_call("timesfm_forecast", error="no series"), _call("forecast_report", {"ok": False}))])
