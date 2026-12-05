from prophet_agent.runtime import contracts


def test_scenario_probability_is_not_misattributed_to_market():
    market = {'kind': 'tool', 'tool': 'prediction_markets', 'result': {}, 'full': {'events': [
        {'url': 'https://example.test/event', 'markets': [{'label': 'hold', 'yes': .987}]}]}}
    scenario = {'kind': 'tool', 'tool': 'scenario_forecast', 'result': {}, 'args': {'scenarios': [
        {'name': 'RBA holds longer than market prices', 'probability': .3, 'probability_source': 'judgement'}]}}
    text = ('- RBA holds longer than market prices (30% probability) → **tested as scenario**.\n'
            'The scenario probabilities are judgement, not market prices: RBA holds longer than market prices 30%.')
    assert not contracts._market_quotes(text, [market, scenario])
    assert contracts._market_quotes('Prediction markets price a hold at 30%.', [market, scenario])
    assert contracts._market_quotes(text.replace('30% probability', '40% probability'), [market, scenario])
    assert contracts._market_quotes(text.split('\n')[0], [market, scenario])
    assert contracts._market_quotes(text, [market])
    assert contracts._market_quotes(text.replace('**tested as scenario**.', '**tested as scenario**, Polymarket prices hold at 40%.'),
                                    [market, scenario])
    exaggerated = '- RBA holds longer than market prices (3000% probability) → **tested as scenario**.'
    assert not contracts._judgement_scenario_bullet(exaggerated, text, [market, scenario])
