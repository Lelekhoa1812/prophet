"""A league catalogue names social and political families, not only on-pitch ones.

EPL research can miss cost of living and regulation when those families are absent from the suggestions.
They remain suggestions: nothing requires them to be recorded.
"""
from prophet_agent.research import driver_families as dfam


def test_sports_league_suggests_social_and_political_families():
    keys = set(dfam.family_keys("sports_league"))
    assert "social_conditions" in keys
    assert "political_regulatory" in keys
    assert dfam.dimension_of("social_conditions") == "social"
    assert dfam.dimension_of("political_regulatory") == "political"
    assert dfam.dimension_of("regulation_finance") == "political"
    assert dfam.dimension_of("management") == "industrial"
    assert dfam.dimension_of("availability") == "social"
