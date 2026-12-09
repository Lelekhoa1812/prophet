"""Synthetic provenance checks: a request is not an observed market price."""
import pytest
from prophet_agent.runtime import prediction_quality as pq


import pytest as _pytest_relabel


@_pytest_relabel.fixture(autouse=True)
def _legacy_relabel(monkeypatch):
    """These tests pin the relabel path, kept behind MARKET_LABEL_STRICT (owner decision 2026-12-09 turned it off)."""
    from prophet_agent.runtime import prediction_quality
    monkeypatch.setattr(prediction_quality, "MARKET_LABEL_STRICT", False)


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


def _live_rba_string_market_history(probability=.012):
    url = 'https://polymarket.com/event/reserve-bank-of-australia-decision-in-december-2026'
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'step': 9, 'args': {'query': 'Reserve Bank of Australia decision'},
              'result': {'as_of': '2026-12-06', 'events': [{
                  'ends': '2026-12-08', 'markets': ['No change: 98.5%', '25 bps increase: 1.2%',
                                                     '25 bps decrease: 0.1%', '50+ bps increase: 0.1% (thin)'],
                  'title': 'Reserve Bank of Australia Decision in December', 'url': url, 'volume': 148886,
              }]}}
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'RBA hikes 25bp at Dec 2026 meeting', 'probability': probability, 'probability_source': 'market',
        'evidence': f'prediction_markets step 9, event url {url}',
        'why': f'Prediction market prices a {100 * probability:g}% chance of a 25bp hike at the 8 Dec 2026 meeting',
    }]}}
    return market, call


def test_live_string_market_rows_accept_the_matching_rba_yes_price():
    """Round 20261206-025752: prediction_markets serializes structured event quotes as strings."""
    market, call = _live_rba_string_market_history()
    check = pq.check_market_probability([market, call])
    assert check and check['ok']


def test_live_string_market_rows_repair_to_the_yes_price_and_rationale():
    market, call = _live_rba_string_market_history(probability=.015)
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    repaired = fixed['scenarios'][0]
    assert repaired['probability_source'] == 'market'
    assert repaired['probability'] == .012
    assert '1.2%' in repaired['why']
    assert '1.5%' not in repaired['why']


def test_market_repair_uses_the_cited_step_and_replaces_a_stale_event_url():
    correct_url = 'https://polymarket.com/event/reserve-bank-of-australia-decision-in-december-2026'
    stale_url = 'https://polymarket.com/event/rba-cash-rate-dec-2026'
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'step': 9, 'args': {},
              'result': {'events': [{'title': 'Reserve Bank of Australia Decision in December',
                                    'ends': '2026-12-08', 'url': correct_url,
                                    'markets': ['25 bps increase: 1.2%']}]},
              'full': {'as_of': '2026-12-06', 'events': [{'title': 'Reserve Bank of Australia Decision in December',
                     'ends': '2026-12-08', 'url': correct_url, 'exclusive': True, 'coherent': True,
                     'markets': [{'label': '25 bps increase', 'question':
                                 'Reserve Bank of Australia increases interest rates by 25 bps at the December 2026 meeting?',
                                 'yes': .0125, 'thin': False}]}]}}
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'RBA hikes 25bp at Dec 2026 meeting', 'probability': .015, 'probability_source': 'market',
        'evidence': f'prediction_markets step 9, event url {stale_url}',
        'why': 'Prediction market prices a 1.5% chance of a 25bp hike at the 8 Dec 2026 meeting',
    }]}}
    history = [market, call]
    assert pq.check_market_probability(history) and not pq.check_market_probability(history)['ok']
    fixed = pq.market_source_fix(history)
    assert fixed is not None
    repaired = fixed['scenarios'][0]
    assert repaired['probability_source'] == 'market'
    assert repaired['probability'] == .0125
    assert correct_url in repaired['evidence'] and stale_url not in repaired['evidence']
    assert '1.25%' in repaired['why'] and '1.5%' not in repaired['why']
    repaired_call = {**call, 'args': fixed}
    check = pq.check_market_probability([market, repaired_call])
    assert check and check['ok']


def test_stale_url_repair_works_from_live_string_rows_alone():
    market, call = _live_rba_string_market_history(probability=.015)
    stale_url = 'https://polymarket.com/event/rba-cash-rate-dec-2026'
    call['args']['scenarios'][0]['evidence'] = f'prediction_markets step 9, event url {stale_url}'
    assert not pq.check_market_probability([market, call])['ok']
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    repaired = fixed['scenarios'][0]
    assert repaired['probability'] == .012
    assert 'reserve-bank-of-australia-decision-in-december-2026' in repaired['evidence']
    assert stale_url not in repaired['evidence']


@pytest.mark.parametrize('wrong_event', [
    {'title': 'Bank of Canada Decision in December 2026', 'ends': '2026-12-09'},
    {'title': 'Reserve Bank of Australia Decision in February 2027', 'ends': '2027-02-09'},
])
def test_stale_url_repair_rejects_a_cited_step_for_the_wrong_event_or_horizon(wrong_event):
    market, call = _live_rba_string_market_history(probability=.015)
    event = market['result']['events'][0]
    event.update(wrong_event)
    event['markets'] = ['25 bps increase: 1.2%']
    call['args']['scenarios'][0]['evidence'] = (
        'prediction_markets step 9, event url https://polymarket.com/event/stale-rba-december'
    )
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    assert fixed['scenarios'][0]['probability_source'] == 'judgement'


def test_unmatched_market_downgrade_removes_unsupported_price_claims():
    market = _market_event('Fed funds rate after Jan 2027 meeting', 'Above 3.25%', yes=.97)
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'scenarios': [{
        'name': 'Fed easing cycle begins in H1 2027', 'probability': .35, 'probability_source': 'market',
        'evidence': 'prediction_markets step 1 (Kalshi pricing); driver_map step 2 monetary policy',
        'why': 'Prediction market prices a 35% chance of an easing cycle; lower real yields support gold',
    }]}}
    fixed = pq.market_source_fix([market, call])
    assert fixed and fixed['scenarios'][0]['probability_source'] == 'judgement'
    repaired = fixed['scenarios'][0]
    assert repaired['evidence'] == 'driver_map step 2 monetary policy'
    assert 'Prediction market' not in repaired['why'] and '35%' not in repaired['why']
    assert 'lower real yields support gold' in repaired['why']


def test_market_downgrade_keeps_a_cited_tool_result_as_scenario_shift_evidence():
    """The market source can support the scenario rationale after its unmatched price claim is removed."""
    market = _market_event('Fed funds rate after Jan 2027 meeting', 'Above 3.25%', yes=.97)
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'Fed holds rates higher for longer', 'probability': .3, 'probability_source': 'market',
        'evidence': 'prediction_markets step 1',
        'why': 'Kalshi prices rates above 3.25% through Jan 2027; higher-for-longer compresses equity multiples',
    }]}}
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    repaired = fixed['scenarios'][0]
    assert repaired['probability_source'] == 'judgement'
    assert repaired['evidence'] == 'prediction_markets step 1'
    assert 'Kalshi prices' not in repaired['why']
    assert 'higher-for-longer compresses equity multiples' in repaired['why']


def test_matching_market_quote_reconciles_conflicting_rationale_even_when_price_is_unchanged():
    market, call = _live_rba_string_market_history(probability=.012)
    call['args']['scenarios'][0]['why'] = (
        'Prediction market prices a 1.5% chance of a 25bp hike; sticky inflation keeps pressure on the RBA'
    )
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    why = fixed['scenarios'][0]['why']
    assert '1.2% chance' in why
    assert '1.5%' not in why
    assert 'sticky inflation keeps pressure on the RBA' in why


def test_thin_live_string_quote_is_not_used_to_repair_a_market_scenario():
    market, call = _live_rba_string_market_history(probability=.001)
    call['args']['scenarios'][0]['name'] = 'RBA hikes 50 bps at Dec 2026 meeting'
    market['result']['events'][0]['markets'][-1] = '50+ bps increase: 0.1% (thin)'
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    assert fixed['scenarios'][0]['probability_source'] == 'judgement'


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


def test_a_market_scenario_with_only_a_mismatched_quote_becomes_judgement_with_evidence_the_tool_accepts():
    """Round 20261207-002346 (GOLD): the only evidence was a Kalshi 'this year' price for an event written 'within 2027'.
    The fix dropped it, left the evidence empty, and scenario_forecast refused the demoted scenario."""
    from prophet_agent.forecast import scenarios as sc
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'step': 11, 'args': {},
              'result': {'events': [{'title': 'Recession this year?', 'ends': '2026-12-31',
                                     'url': 'https://kalshi.com/markets/kxrecssnber', 'markets': ['Yes: 1.5%']}]}}
    call = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {'forecast': {}}, 'args': {'pack': 'p', 'scenarios': [{
        'name': 'US recession within 2027', 'probability': 0.015, 'probability_source': 'market', 'shift_pct': -10,
        'evidence': "Kalshi 'Recession this year?' contract priced at 1.5% as of 2026-12-07"}]}}
    fixed = pq.market_source_fix([market, call])
    assert fixed is not None
    scenario = fixed['scenarios'][0]
    assert scenario['probability_source'] == 'judgement'
    assert len(scenario['evidence'].strip()) >= 6 and '1.5%' not in scenario['evidence']
    assert sc.validate(fixed['scenarios'], 5, None)[0]['name'] == 'US recession within 2027'
