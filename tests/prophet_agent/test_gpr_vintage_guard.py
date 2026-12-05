"""Historical GPR must not be scored from a single revised workbook."""
import numpy as np

from prophet_agent.forecast import candidates
from prophet_agent.opendata import risk_indices
import importlib

risk_tool = importlib.import_module('prophet_agent.tools.risk_regime_tool')


def _index(key, *args):
    rows = [(f'{year:04d}-{month:02d}-28', float((year * 12 + month) % 31))
            for year in range(2000, 2021) for month in range(1, 13)]
    return {'key': key, 'label': 'GPR', 'url': 'https://example.test/gpr.xls', 'rows': rows, 'last': rows[-1][0]}


def test_revised_gpr_is_not_used_as_a_point_in_time_candidate_or_regime(monkeypatch):
    monkeypatch.setattr(risk_indices, 'fetch_index', _index)
    dates = [f'{y:04d}-{m:02d}-01' for y in range(2000, 2020) for m in range(1, 13)]
    y = np.arange(len(dates), dtype=float) + 100
    labels, _, notes = candidates.regime_labels(dates, domain='precious_metal', place=None, fetch=lambda _: b'')
    assert labels is None and any('vintage' in n.lower() for n in notes)
    def unavailable(_url):
        raise ValueError('not available in this test')
    built, notes = candidates.structural_candidates(y, candidates.cutoffs(dates), domain='precious_metal', place=None,
                                                    target='gold', fetch=unavailable)
    assert all(c.name != 'risk_index_model' for c in built)
    assert any('vintage' in n.lower() for n in notes)


def test_revised_gpr_event_study_is_not_reported_as_measured(monkeypatch):
    dates = [f'{y:04d}-{m:02d}-01' for y in range(2000, 2020) for m in range(1, 13)]
    monkeypatch.setattr(risk_tool, 'resolve_series', lambda _: [('gold', np.arange(len(dates), dtype=float) + 100)])
    monkeypatch.setattr(risk_tool, 'run_dates', lambda *_: dates)
    monkeypatch.setattr(risk_indices, 'fetch_index', _index)
    out = risk_tool._run({'source': {'run_id': 'r'}, 'goal': 'forecast gold price', 'horizon': 12}, 'key', fetch=lambda _: b'')
    gpr = next(s for s in out['event_studies'] if s['index'] == 'gpr')
    assert not gpr['measured'] and 'vintage' in gpr['reason'].lower()
    assert 'shift' not in gpr
    assert out['today']['index'] == 'gpr'
    assert out['today']['month'] == '2020-12' and out['today']['value'] == _index('gpr')['rows'][-1][1]
