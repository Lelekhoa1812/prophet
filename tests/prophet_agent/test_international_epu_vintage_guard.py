"""Synthetic checks for international EPU inputs lacking point-in-time vintages."""
import importlib
import numpy as np
import pytest
from prophet_agent.forecast import candidates
from prophet_agent.opendata import risk_indices

risk_tool = importlib.import_module('prophet_agent.tools.risk_regime_tool')


def index(key, *args):
    rows = [(f'{year:04d}-{month:02d}-28', float((year * 12 + month) % 31))
            for year in range(2000, 2021) for month in range(1, 13)]
    return {'key': key, 'label': key, 'url': 'https://example.test/index', 'rows': rows, 'last': rows[-1][0]}


@pytest.mark.parametrize(('domain', 'place', 'key', 'goal'), [
    ('policy_rate', 'Australia', 'epu_au', 'forecast Australia cash rate'),
    ('labour_market', 'Vietnam', 'epu_global', 'forecast Vietnam unemployment'),
])
def test_international_epu_not_used_for_historical_regimes_or_event_studies(monkeypatch, domain, place, key, goal):
    monkeypatch.setattr(risk_indices, 'fetch_index', index)
    dates = [f'{y:04d}-{m:02d}-01' for y in range(2000, 2020) for m in range(1, 13)]
    values = np.arange(len(dates), dtype=float) + 100
    labels, _, notes = candidates.regime_labels(dates, domain=domain, place=place, fetch=lambda _: b'')
    assert labels is None and any('vintage' in n.lower() for n in notes)
    monkeypatch.setattr(risk_tool, 'resolve_series', lambda _: [('target', values)])
    monkeypatch.setattr(risk_tool, 'run_dates', lambda *_: dates)
    out = risk_tool._run({'source': {'run_id': 'r'}, 'goal': goal, 'horizon': 12}, 'key', fetch=lambda _: b'')
    study = next(s for s in out['event_studies'] if s['index'] == key)
    assert not study['measured'] and 'vintage' in study['reason'].lower() and 'shift' not in study
    assert out['today']['index'] == key and out['today']['value'] == index(key)['rows'][-1][1]


def test_australian_epu_not_used_for_historical_candidate(monkeypatch):
    monkeypatch.setattr(risk_indices, 'fetch_index', index)
    dates = [f'{y:04d}-{m:02d}-01' for y in range(2000, 2020) for m in range(1, 13)]
    values = np.arange(len(dates), dtype=float) + 100
    def unavailable(_url):
        raise ValueError('not available in this test')
    built, notes = candidates.structural_candidates(values, candidates.cutoffs(dates), domain='policy_rate',
                                                    place='Australia', target='cash rate', fetch=unavailable)
    assert all(c.name != 'risk_index_model' for c in built) and any('vintage' in n.lower() for n in notes)
