"""The report's own blend and rule-fallback backtests use the series calendar, as backtest_series already does."""
import json

import numpy as np

from prophet_agent.tools import report_tool
from prophet_agent.tools import series_io

RID = "b6d2f9c8e4a35f2b0d9e8f7a6b5c4d3e"


def _save(tmp_path, monkeypatch):
    root = tmp_path / "sandbox"
    run = root / RID / "out"
    run.mkdir(parents=True)
    dates = [f"2020-{m:02d}-01" for m in range(1, 13)] + [f"2021-{m:02d}-01" for m in range(1, 13)] + [
        f"2022-{m:02d}-01" for m in range(1, 13)]
    values = list(np.linspace(10, 20, len(dates)))
    (run / "series.json").write_text(json.dumps({"series": values, "dates": dates}), encoding="utf-8")
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", root)
    return values, dates


def test_blend_centre_passes_saved_dates_into_the_rolling_backtest(tmp_path, monkeypatch):
    values, dates = _save(tmp_path, monkeypatch)
    seen = {}

    def wrapped(series, horizon, **kwargs):
        seen["dates"] = kwargs.get("dates")
        raise ValueError("stop after capturing dates")

    monkeypatch.setattr("prophet_agent.forecast.rolling.rolling_backtest", wrapped)
    fc = {"point": [1.0, 2.0, 3.0], "quantiles": {}}
    report_tool._blend_centre(fc, values, {"source": {"run_id": RID, "file": "out/series.json"}})
    assert seen.get("dates") == dates


def test_rule_fallback_passes_saved_dates_into_the_rolling_backtest(tmp_path, monkeypatch):
    values, dates = _save(tmp_path, monkeypatch)
    seen = {}

    def wrapped(series, horizon, n_origins, season, control, combine, price, dates=None, freq_hint=None):
        seen["dates"] = dates
        raise ValueError("stop after capturing dates")

    monkeypatch.setattr("prophet_agent.tools.data_tools._rolling_with_price", wrapped)
    fc = {"point": [1.0, 2.0, 3.0]}
    report_tool._rule_fallback(fc, values, {"source": {"run_id": RID, "file": "out/series.json"}}, "no room", [])
    assert seen.get("dates") == dates
