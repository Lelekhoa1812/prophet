"""Synthetic regression for market prices attributed to the wrong Fed event."""
from prophet_agent.runtime import contracts


def market(question, label, price):
    return {'kind': 'tool', 'tool': 'prediction_markets', 'result': {'events': [
        {'url': 'https://example.test/fed', 'markets': [
            {'label': label, 'question': question, 'yes': price, 'thin': False}]}]}}


def test_threshold_price_is_not_a_rate_cut_probability():
    threshold = market("Will the upper bound of the federal funds rate be above 3.25% following the Fed's Jan 27, 2027 meeting?", 'Above 3.25%', .97)
    claim = 'Fed rate cuts in 2027 (88.3%, judgement informed by Kalshi fed-funds futures showing 97% probability of cuts by Jan 2027).'
    assert contracts._market_quotes(claim, [threshold])
    actual_cut = market('Will the Fed cut rates by Jan 2027?', 'Fed cut rates by Jan 2027', .97)
    assert not contracts._market_quotes('Kalshi shows a 97% probability of Fed rate cuts by Jan 2027.', [actual_cut])
    assert contracts._market_quotes('Kalshi shows a 97% probability of Fed rate cuts by Mar 2027.', [actual_cut])
    assert contracts._market_quotes('Kalshi shows a 97% probability of Fed rate cuts in 2027.', [actual_cut])
    assert contracts._market_quotes('Kalshi prices a 97% chance that the Fed will cut rates by Jan 2027.', [threshold])
    assert contracts._market_quotes('Kalshi: Fed rate cuts in 2027 have a 97% probability.', [actual_cut])
    assert contracts._market_quotes('Kalshi says 97% chance Fed cuts rates by Jan 2027.', [threshold])
    annual_cut = market('Will the Fed cut rates in 2027?', 'Fed cut rates in 2027', .97)
    assert not contracts._market_quotes('Kalshi shows a 97% probability of Fed rate cuts in 2027.', [annual_cut])
    assert not contracts._market_quotes('The 88.3% Fed rate cut scenario is judgement, not market prices.', [threshold])
