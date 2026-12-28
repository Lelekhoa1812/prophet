"""The lead sees the driver_map record contract without a load, so a live mission can record outside factors."""
from prophet_agent.runtime.capabilities import tool_lines
from prophet_agent.tools import default_tools


def test_the_lead_listing_shows_the_driver_map_record_contract():
    listing = tool_lines(default_tools(), [])
    assert "driver_map" in listing
    # The deferred compact listing names the tool and hides the record arguments.
    assert "action record" in listing or "action:" in listing
    assert "findings" in listing
