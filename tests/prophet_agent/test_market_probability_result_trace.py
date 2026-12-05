"""Synthetic provenance checks: a request is not an observed market price."""
import pytest
from prophet_agent.runtime import prediction_quality as pq

URL = 'https://example.test/fed-market'


def scenario(evidence, name='Fed rate cut at Jan 2027 meeting'):
    return {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'scenarios': [
        {'name': name, 'probability': .4, 'probability_source': 'market', 'evidence': evidence}]}}


@pytest.mark.parametrize('evidence', [URL, URL + '.', 'web_fetch step 1'])
def test_unstructured_web_page_does_not_establish_a_market_probability(evidence):
    fetched = {'kind': 'tool', 'tool': 'web_fetch', 'args': {'url': URL, 'probability': .4},
               'result': {'text': 'The page does not give the claimed probability.'}}
    assert not pq.check_market_probability([fetched, scenario(evidence)])['ok']
    fetched['result']['text'] = 'The event has a 40% market-implied probability.'
    assert not pq.check_market_probability([fetched, scenario(evidence)])['ok']


def test_a_direct_web_market_statement_must_match_scenario_event_and_scope():
    fetched = {'kind': 'tool', 'tool': 'web_fetch', 'args': {'url': URL},
               'result': {'text': 'Fed cuts rates at the January 2027 meeting have a 40% market-implied probability.'}}
    check = pq.check_market_probability([fetched, scenario('web_fetch step 1')])
    assert check and check['ok']


def test_hash_fragment_is_not_a_market_probability():
    """Round 20261206-005805 (AURATE): regex dot in 0.55 matched 0f55 in a SHA-256."""
    digest = 'd9d42cf4f22798814371d3ba72ac9aa0a5c83e0f55cf8a05d6a5877b70b1c836'
    fetched = {'kind': 'tool', 'tool': 'web_fetch', 'args': {'url': URL},
               'result': {'sha256': digest, 'text': f'Market-implied RBA cuts page hash {digest}.'}}
    broad = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'scenarios': [
        {'name': 'RBA cuts gradually', 'probability': .55, 'probability_source': 'market',
         'evidence': 'web_fetch step 1'}]}}
    check = pq.check_market_probability([fetched, broad])
    assert check and not check['ok']


def test_prediction_market_price_must_be_yes_not_a_bid_or_other_field():
    fetched = {'kind': 'tool', 'tool': 'prediction_markets', 'args': {}, 'result': {'events': [
        {'title': 'Fed funds rate after Jan 2027 meeting', 'markets': [
            {'label': 'Fed cuts rates in January 2027', 'question': 'Will the Fed cut rates in January 2027?',
             'yes': .35, 'bid': .4, 'volume': 40, 'thin': False}]}]}}
    assert not pq.check_market_probability([fetched, scenario('prediction_markets step 1')])['ok']
    fetched['result']['events'][0]['markets'][0]['yes'] = .4
    assert pq.check_market_probability([fetched, scenario('prediction_markets step 1')])['ok']


def _market_event(title, label, yes=.4):
    return {'kind': 'tool', 'tool': 'prediction_markets', 'args': {}, 'result': {'events': [
        {'title': title, 'markets': [{'label': label, 'question': label, 'yes': yes, 'thin': False}]}]}}


def test_unrelated_web_rate_figure_cannot_price_a_market_scenario_or_resist_downgrade():
    """Round 20261206-015547 (GOLD): a cited 0.25 pp rate change was mistaken for a 25% cut probability."""
    market = _market_event('Fed funds rate after Jan 2027 meeting', 'Above 3.25%', yes=.97)
    market['result']['source'] = 'Kalshi'
    research = {'kind': 'tool', 'tool': 'web_research', 'step': 2, 'args': {},
                'result': {'text': 'The Bank of England raised Bank Rate by 0.25 percentage points.'}}
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'scenarios': [{
        'name': 'Fed cuts faster than priced', 'probability': .25, 'probability_source': 'market',
        'evidence': 'prediction_markets step 1 (Kalshi fed funds), web_research step 2, sub-agent a5 report'}]}}
    history = [market, research, call]
    check = pq.check_market_probability(history)
    assert check and not check['ok']
    fixed = pq.market_source_fix(history)
    assert fixed and fixed['scenarios'][0]['probability_source'] == 'judgement'


def test_same_price_on_an_unrelated_contract_does_not_price_the_scenario():
    unrelated = _market_event('World Cup 2027 champion', 'Spain wins the World Cup in 2027')
    check = pq.check_market_probability([unrelated, scenario('prediction_markets step 1')])
    assert check and not check['ok']


def test_a_matching_cut_contract_and_meeting_horizon_prices_the_scenario():
    matching = _market_event('Fed funds rate after Jan 2027 meeting',
                             'The Fed cuts rates at the January 2027 meeting')
    check = pq.check_market_probability([matching, scenario('prediction_markets step 1')])
    assert check and check['ok']


def test_a_month_only_contract_end_date_does_not_price_a_broad_rba_scenario():
    """Round 20261205-231443 (AURATE): the Feb 2027 no-change quote was assigned to a 36-month broad scenario."""
    url = 'https://polymarket.com/event/reserve-bank-of-australia-decision-in-february-2027'
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'args': {}, 'result': {'as_of': '2026-12-05', 'events': [{
        'title': 'Reserve Bank of Australia Decision in February?', 'url': url, 'ends': '2027-02-09',
        'exclusive': True, 'coherent': True, 'markets': [{
            'label': 'No Change',
            'question': 'Will the Reserve Bank of Australia make no change to the cash rate target at the February meeting?',
            'yes': 0.795, 'thin': False,
        }]}]}}
    broad = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'RBA holds longer (inflation sticky)', 'probability': 0.795, 'probability_source': 'market',
        'evidence': url, 'start': 1, 'end': 36,
    }]}}
    check = pq.check_market_probability([market, broad])
    assert check and not check['ok']


def test_a_month_only_contract_end_date_completes_an_explicit_meeting_scope():
    url = 'https://polymarket.com/event/reserve-bank-of-australia-decision-in-february-2027'
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'args': {}, 'result': {'as_of': '2026-12-05', 'events': [{
        'title': 'Reserve Bank of Australia Decision in February?', 'url': url, 'ends': '2027-02-09',
        'exclusive': True, 'coherent': True, 'markets': [{
            'label': 'No Change',
            'question': 'Will the Reserve Bank of Australia make no change to the cash rate target at the February meeting?',
            'yes': 0.795, 'thin': False,
        }]}]}}
    exact = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'RBA makes no change at the February 2027 meeting', 'probability': 0.795,
        'probability_source': 'market', 'evidence': url,
    }]}}
    check = pq.check_market_probability([market, exact])
    assert check and check['ok']


def _rba_december_hike_history(probability_source='market', probability=0.15):
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'args': {}, 'result': {'as_of': '2026-12-05', 'events': [{
        'title': 'Reserve Bank of Australia Decision in December', 'url': 'https://market.test/rba-december',
        'exclusive': True, 'coherent': True, 'markets': [{
            'label': '25 bps increase',
            'question': "Reserve Bank of Australia increases interest rates by 25 bps at the December 2026 meeting?",
            'yes': 0.0125, 'thin': False,
        }]}]}}
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'Inflation persists, RBA hikes 25bp at Dec 2026 meeting', 'probability': probability,
        'probability_source': probability_source, 'evidence': 'prediction_markets step 1 (1.3% hike probability)',
        'shift_pct': 8,
    }]}}
    return market, call


def test_market_scenario_uses_the_matching_contract_yes_price_instead_of_downgrading_it():
    market, call = _rba_december_hike_history()
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    scenario = fixed['scenarios'][0]
    assert scenario['probability_source'] == 'market'
    assert scenario['probability'] == 0.0125
    repaired = {**call, 'args': fixed}
    check = pq.check_market_probability([market, repaired])
    assert check and check['ok']


def test_a_matching_liquid_contract_cannot_be_left_as_a_judgement_probability():
    market, call = _rba_december_hike_history(probability_source='judgement')
    check = pq.check_market_probability([market, call])
    assert check and not check['ok']
    assert '0.0125' in check['detail']


def test_a_thin_matching_contract_does_not_count_as_a_market_probability():
    thin = _market_event('Fed funds rate after Jan 2027 meeting',
                         'The Fed cuts rates at the January 2027 meeting')
    thin['result']['events'][0]['markets'][0]['thin'] = True
    check = pq.check_market_probability([thin, scenario('prediction_markets step 1')])
    assert check and not check['ok']


def test_a_single_january_meeting_contract_does_not_price_an_annual_scenario():
    january = _market_event('Fed funds rate after Jan 2027 meeting', 'The Fed cuts rates at the January 2027 meeting')
    annual = scenario('prediction_markets step 1', 'Fed cuts rates in 2027')
    check = pq.check_market_probability([january, annual])
    assert check and not check['ok']


def test_a_yearwide_contract_can_price_the_same_annual_scenario():
    annual_market = _market_event('Will the Fed cut at any meeting in 2027?',
                                  'The Fed cuts rates at any meeting in 2027')
    check = pq.check_market_probability([annual_market,
                                         scenario('prediction_markets step 1', 'Fed cuts rates in 2027')])
    assert check and check['ok']


def test_a_url_citation_only_uses_the_event_at_that_url():
    matching = {'title': 'Fed funds rate after Jan 2027 meeting', 'url': 'https://market.test/fed-jan', 'markets': [
        {'label': 'The Fed cuts rates at the January 2027 meeting', 'question': 'The Fed cuts rates at the January 2027 meeting',
         'yes': .4, 'thin': False}]}
    unrelated = {'title': 'World Cup 2027 champion', 'url': 'https://market.test/world-cup', 'markets': [
        {'label': 'Spain wins the World Cup in 2027', 'question': 'Spain wins the World Cup in 2027',
         'yes': .4, 'thin': False}]}
    fetched = {'kind': 'tool', 'tool': 'prediction_markets', 'args': {},
               'result': {'events': [matching, unrelated]}}
    check = pq.check_market_probability([fetched, scenario('https://market.test/world-cup')])
    assert check and not check['ok']


def test_a_january_threshold_contract_does_not_price_higher_for_longer_through_midyear():
    january = _market_event('Fed funds rate after Jan 2027 meeting', 'Above 3.75%')
    scenario_call = scenario('prediction_markets step 1', 'Fed holds rates higher through mid-2027')
    check = pq.check_market_probability([january, scenario_call])
    assert check and not check['ok']


def test_a_different_rate_threshold_does_not_price_the_scenario():
    threshold = _market_event('Fed funds rate in 2027', 'Above 3.75% in 2027')
    claimed = scenario('prediction_markets step 1', 'Fed rate above 4.00% in 2027')
    check = pq.check_market_probability([threshold, claimed])
    assert check and not check['ok']
    matching = scenario('prediction_markets step 1', 'Fed rate above 3.75% in 2027')
    check = pq.check_market_probability([threshold, matching])
    assert check and check['ok']


def test_a_negated_cut_contract_does_not_price_a_positive_cut_scenario():
    not_cut = _market_event('Fed funds rate after Jan 2027 meeting',
                            'Will the Fed not cut rates at the January 2027 meeting?')
    positive = scenario('prediction_markets step 1', 'Fed rate cut at Jan 2027 meeting')
    check = pq.check_market_probability([not_cut, positive])
    assert check and not check['ok']
    negative = scenario('prediction_markets step 1', 'Fed does not cut rates at Jan 2027 meeting')
    check = pq.check_market_probability([not_cut, negative])
    assert check and check['ok']


def test_a_directional_threshold_does_not_price_an_unspecified_threshold():
    below = _market_event('Fed funds rate in 2027', 'Fed rate below 3.75% in 2027')
    unspecified = scenario('prediction_markets step 1', 'Fed rate at 3.75% in 2027')
    check = pq.check_market_probability([below, unspecified])
    assert check and not check['ok']
    matching = scenario('prediction_markets step 1', 'Fed rate below 3.75% in 2027')
    check = pq.check_market_probability([below, matching])
    assert check and check['ok']


def test_a_first_meeting_contract_does_not_price_any_meeting_scenario():
    first = _market_event('Fed rate cuts in 2027', 'The Fed cuts rates at the first meeting in 2027')
    any_meeting = scenario('prediction_markets step 1', 'Fed rate cuts at any meeting in 2027')
    check = pq.check_market_probability([first, any_meeting])
    assert check and not check['ok']


def test_conflicting_event_title_and_contract_horizons_fail_closed():
    conflicting = _market_event('Fed funds rate after Jan 2027 meeting',
                                'The Fed cuts rates at the December 2027 meeting')
    january = scenario('prediction_markets step 1', 'Fed rate cut at Jan 2027 meeting')
    check = pq.check_market_probability([conflicting, january])
    assert check and not check['ok']
