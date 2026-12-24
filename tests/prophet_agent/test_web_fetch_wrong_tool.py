"""web_fetch sent search queries and no address (four times in the owner's ledger): the refusal names the tool that searches."""
import pytest

from prophet_agent.tools import research_tools


def test_queries_without_an_address_name_the_search_tool():
    with pytest.raises(ValueError, match="url must be.*web_research"):
        research_tools.web_fetch_tool({"queries": ["cash rate forecast 2027"]}, "k")
