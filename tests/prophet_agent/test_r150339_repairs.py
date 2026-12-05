import json

from prophet_agent.runtime import contracts, goal


def test_scan_repair_replaces_invented_regime_with_saved_findings(tmp_path, monkeypatch):
    run = 'a' * 32
    (tmp_path / run / 'out').mkdir(parents=True)
    scan = {'findings': [{'id': 'changepoints.level_shift', 'severity': 'major',
                          'evidence': {'count': 2, 'breaks': [{'at': '2008-12-31'}, {'at': '2023-02-28'}]}}]}
    (tmp_path / run / 'out' / 'scan.json').write_text(json.dumps(scan))
    history = [{'kind': 'tool', 'tool': 'sandbox_python', 'args': {},
                'result': {'run_id': run, 'outputs': ['out/scan.json']}}]
    answer = ('- Scan found two level shifts (2008-12-31, 2023-02-28), no missing values, and a persistent low-volatility regime since 2016. '
              'No seasonality detected.')
    claims = contracts.blocking(contracts._scan_contradictions(answer, history, tmp_path))
    assert claims
    monkeypatch.setattr(goal, 'SANDBOX_ROOT', tmp_path)
    fixed = goal._mechanical_fixes(answer, history, claims)
    assert 'volatility' not in fixed and '2016' not in fixed
    assert '2008-12-31' in fixed and '2023-02-28' in fixed
    assert 'no missing values' in fixed
    assert 'No seasonality detected.' in fixed
    assert not contracts.blocking(contracts._scan_contradictions(fixed, history, tmp_path))
    ambiguous = 'The scan flagged a volatility regime and no missing values.'
    assert contracts.fix_invented_scan_categories(ambiguous, history, tmp_path) == ambiguous
    assert contracts.blocking(contracts._scan_contradictions(ambiguous, history, tmp_path))
