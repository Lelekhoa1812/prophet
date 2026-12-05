"""Synthetic checks for the US EPU revision guard."""
import importlib
import numpy as np
from prophet_agent.forecast import candidates
from prophet_agent.opendata import risk_indices

risk_tool = importlib.import_module('prophet_agent.tools.risk_regime_tool')
scan = importlib.import_module('prophet_agent.tools.driver_scan_tool')


def index(key, *args):
    rows = [(f'{year:04d}-{month:02d}-28', float((year * 12 + month) % 31))
            for year in range(2000, 2021) for month in range(1, 13)]
    return {'key': key, 'label': key, 'url': 'https://example.test/index', 'rows': rows, 'last': rows[-1][0]}


def test_us_epu_is_not_used_in_historical_candidate_regime_or_event_study(monkeypatch):
    monkeypatch.setattr(risk_indices, 'fetch_index', index)
    dates = [f'{y:04d}-{m:02d}-01' for y in range(2000, 2020) for m in range(1, 13)]
    y = np.arange(len(dates), dtype=float) + 100
    labels, _, notes = candidates.regime_labels(dates, domain='equity_index', place='United States', fetch=lambda _: b'')
    assert labels is None and any('vintage' in n.lower() for n in notes)
    def unavailable(_url):
        raise ValueError('not available in this test')
    built, notes = candidates.structural_candidates(y, candidates.cutoffs(dates), domain='equity_index',
                                                    place='United States', target='spx', fetch=unavailable)
    assert all(c.name != 'risk_index_model' for c in built) and any('vintage' in n.lower() for n in notes)
    monkeypatch.setattr(risk_tool, 'resolve_series', lambda _: [('spx', y)])
    monkeypatch.setattr(risk_tool, 'run_dates', lambda *_: dates)
    out = risk_tool._run({'source': {'run_id': 'r'}, 'goal': 'forecast S&P 500 index', 'horizon': 12}, 'key', fetch=lambda _: b'')
    study = next(s for s in out['event_studies'] if s['index'] == 'epu_us')
    assert not study['measured'] and 'vintage' in study['reason'].lower() and 'shift' not in study
    assert out['today']['index'] == 'epu_us' and out['today']['value'] == index('epu_us')['rows'][-1][1]


def test_driver_scan_does_not_score_latest_us_epu_as_point_in_time(monkeypatch):
    dates = [f'{y:04d}-{m:02d}-01' for y in range(2000, 2020) for m in range(1, 13)]
    monkeypatch.setattr(scan, 'resolve_series', lambda _: [('spx', np.arange(len(dates)) + 100)])
    monkeypatch.setattr(scan, 'run_dates', lambda *_: dates)
    monkeypatch.setattr(scan.ds, 'candidates', lambda *_: [{'id': 'USEPUINDXM', 'url': 'https://example.test', 'family': 'policy', 'label': 'US EPU'}])
    fetched = []
    def get(url):
        fetched.append(url)
        raise ValueError('no source')
    out = scan._run({'source': {'run_id': 'r'}, 'goal': 'forecast S&P 500 index', 'horizon': 12}, 'key', get=get)
    assert not fetched and not out['drivers']
    assert 'vintage' in out['not_scored'][0]['reason'].lower()
