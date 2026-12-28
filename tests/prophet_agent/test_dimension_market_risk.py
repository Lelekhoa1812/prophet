"""VIX and similar market-risk families are economic, not social.

A correctly labelled volatility row used to read as a social driver because DIMENSION mapped volatility and risk_appetite
to social. The view block then told the reader that implied volatility was a social factor.
"""
from prophet_agent.research.driver_families import dimension_of


def test_volatility_and_risk_appetite_are_economic_market_risk():
    assert dimension_of("volatility") == "economic"
    assert dimension_of("risk_appetite") == "economic"
