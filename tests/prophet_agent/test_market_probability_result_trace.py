"""Synthetic provenance checks: a request is not an observed market price."""
import pytest
from prophet_agent.runtime import prediction_quality as pq

URL = 'https://example.test/fed-market'


def scenario(evidence):
    return {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'scenarios': [
        {'name': 'Fed rate cut', 'probability': .4, 'probability_source': 'market', 'evidence': evidence}]}}


@pytest.mark.parametrize('evidence', [URL, URL + '.', 'web_fetch step 1'])
def test_market_probability_must_appear_in_cited_result_not_request(evidence):
    fetched = {'kind': 'tool', 'tool': 'web_fetch', 'args': {'url': URL, 'probability': .4},
               'result': {'text': 'The page does not give the claimed probability.'}}
    assert not pq.check_market_probability([fetched, scenario(evidence)])['ok']
    fetched['result']['text'] = 'The event has a 40% market-implied probability.'
    assert pq.check_market_probability([fetched, scenario(evidence)])['ok']


def test_prediction_market_price_must_be_yes_not_a_bid_or_other_field():
    fetched = {'kind': 'tool', 'tool': 'prediction_markets', 'args': {}, 'result': {'events': [
        {'markets': [{'label': 'cut', 'yes': .35, 'bid': .4, 'volume': 40}]}]}}
    assert not pq.check_market_probability([fetched, scenario('prediction_markets step 1')])['ok']
    fetched['result']['events'][0]['markets'][0]['yes'] = .4
    assert pq.check_market_probability([fetched, scenario('prediction_markets step 1')])['ok']
