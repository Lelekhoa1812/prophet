"""A recorded driver with a route still appears in the code-written view, even when no source sized the push.

AURATE 251c7e4e (2026-12-28) recorded inflation, employment and the cash rate with routes and an explicit
"no published coefficient" reason. The delivered answer had no driver table, because the view only printed
findings that were sized or countered.
"""
from prophet_agent.runtime import driver_quality as dq


def _history():
    url = "https://www.rba.gov.au/monetary-policy/about.html"
    fetch = {"kind": "tool", "tool": "web_fetch", "args": {"url": url},
             "result": {"ok": True, "url": url, "text": "The Board sets the cash rate target to achieve the inflation target."}}
    rec = {"kind": "tool", "tool": "driver_map",
           "args": {"action": "record", "target": "RBA cash rate", "domain": "policy_rate", "findings": [
               {"family": "inflation", "signal": "CPI relative to the 2-3 per cent band", "kind": "researched",
                "direction": "up", "effect": "above-band inflation keeps policy tight", "evidence": url,
                "route": "inflation above band -> Board raises target",
                "size": "not published; no reaction-function coefficient"}]},
           "result": {"ok": True, "findings": []}}
    return [fetch, rec]


def test_an_unsized_traced_finding_still_appears_in_the_view_block():
    view = dq.view_block(_history(), "RBA cash rate, next 5 years")
    assert "inflation" in view
    assert "inflation above band" in view or "Board raises target" in view
    assert "not sized" in view.lower() or "no reaction-function" in view.lower()
