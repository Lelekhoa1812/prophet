"""A dated series is backtested with its calendar, so the season matches the dates the health check already uses."""
import json

import numpy as np

from prophet_agent.tools import data_tools
from prophet_agent.tools import series_io

RID = "a5c1e8b7f3d24e1a9c8d7e6f5a4b3c2d"


def test_backtest_series_passes_saved_dates_into_the_rolling_backtest(tmp_path, monkeypatch):
    seen = {}

    def wrapped(series, horizon, n_origins, season, control, combine, price, dates=None, freq_hint=None):
        seen["dates"] = dates
        seen["freq_hint"] = freq_hint
        return {"ok": True, "n": len(series), "season_used": 12}

    monkeypatch.setattr(data_tools, "_rolling_with_price", wrapped)
    root = tmp_path / "sandbox"
    run = root / RID / "out"
    run.mkdir(parents=True)
    dates = [f"2020-{m:02d}-01" for m in range(1, 13)] + [f"2021-{m:02d}-01" for m in range(1, 13)] + [
        f"2022-{m:02d}-01" for m in range(1, 13)]
    values = list(np.linspace(10, 20, len(dates)))
    (run / "series.json").write_text(json.dumps({"series": values, "dates": dates}), encoding="utf-8")
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", root)

    out = data_tools._backtest({"source": {"run_id": RID, "file": "out/series.json"}, "horizon": 3}, "k")
    assert out["ok"] is True
    assert seen.get("dates") == dates
