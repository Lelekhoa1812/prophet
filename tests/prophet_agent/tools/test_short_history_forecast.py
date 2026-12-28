"""A short dated history still gets the forecast that was asked for.

Live GOLD 2026-12-28: 25 monthly points, horizon 12. forecast_report refused because a backtest needs 32 points, and the
planner retried the same call until the mission stalled. Thin history widens the range; it does not cancel the forecast.
The backtest stays refused, and the pack says so.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools import report_tool as rt
from prophet_agent.tools import series_io

RID = "c7e3a0d9f5b46c3d1e0f9a8b7c6d5e4f"


class _Engine:
    checkpoint = "stub"
    global_context = 32

    def forecast_batch(self, series_list, horizon):
        point = np.full((len(series_list), horizon), 100.0)
        quant = np.repeat(point[:, :, None], 9, axis=2)
        return Forecast(point, quant)


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _Engine()))


def test_a_short_monthly_history_still_builds_the_forecast_pack(engine, tmp_path, monkeypatch):
    root = tmp_path / "sandbox"
    run = root / RID / "out"
    run.mkdir(parents=True)
    dates = [f"{2024 + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}-01" for m in range(1, 26)]
    values = list(np.linspace(2000, 3600, len(dates)))
    (run / "series.json").write_text(json.dumps({"series": values, "dates": dates}), encoding="utf-8")
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", root)
    out = rt._run({"source": {"run_id": RID, "file": "out/series.json"}, "horizon": 12,
                   "title": "Gold", "goal": "forecast gold month by month over the next year"}, "k")
    fc = out["forecast"]
    assert len(fc["point"]) == 12
    note = str(fc.get("history_note") or out.get("history_note") or "")
    assert "backtested" in note and "25" in note
    assert "longest horizon" in note.lower() and "still delivered" in note
