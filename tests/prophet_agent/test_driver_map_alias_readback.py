"""A driver_map record sent under a live alias still counts after the call succeeds.

The tool reads `records` and a missing `action` as a record. The ledger keeps the planner's original
arguments. Read-back that looks only for `action == "record"` and `findings` then drops the map, so the
view block and the impact map stay empty.
"""
from prophet_agent.runtime.driver_quality import view_block
from prophet_agent.runtime.impact_map import impact_map_for
from prophet_agent.runtime.prediction_quality import driver_state
from prophet_agent.tools.fundamentals_tool import _driver_map

URL = "https://www.rba.gov.au/monetary-policy/about.html"


def _history(args: dict) -> list[dict]:
    fetch = {"kind": "tool", "tool": "web_fetch", "args": {"url": URL},
             "result": {"ok": True, "url": URL,
                        "text": "The Board sets the cash rate target to achieve the inflation target."}}
    result = _driver_map(args, "k")
    return [fetch, {"kind": "tool", "tool": "driver_map", "args": args, "result": result}]


def test_a_records_alias_still_appears_in_driver_state_and_the_view():
    args = {"records": [{"family": "inflation", "signal": "CPI 3.1% y/y", "kind": "researched",
                         "direction": "up", "effect": "Board tends to raise the cash rate",
                         "evidence": URL, "route": "inflation -> cash rate"}]}
    history = _history(args)
    state = driver_state(history, "RBA cash rate")
    assert [f["family"] for f in state["good"]] == ["inflation"]
    view = view_block(history, "RBA cash rate")
    assert "inflation" in view
    assert impact_map_for(history, "RBA cash rate").get("empty") is not True


def test_a_record_that_omitted_action_still_counts():
    args = {"findings": [{"family": "inflation", "signal": "CPI 3.1% y/y", "kind": "researched",
                          "direction": "up", "effect": "Board tends to raise the cash rate",
                          "evidence": URL, "route": "inflation -> cash rate"}]}
    history = _history(args)
    state = driver_state(history, "RBA cash rate")
    assert [f["family"] for f in state["good"]] == ["inflation"]
