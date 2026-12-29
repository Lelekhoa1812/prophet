"""Audit items 2 to 5 for timesfm_forecast: the result states what it does not guarantee and dates the points it shows.

2. The band is not calibrated here (calibrate is ignored by this tool; forecast/calibrate.py records 72 percent live coverage
   for an 80 percent band), so the result config says so.
3. A history under 8 usable points is still forecast (short histories are a design choice, see
   tests/prophet_agent/tools/test_short_history_forecast.py), but the result flags it.
4. A horizon above 64 spans more than one output patch, so the result flags it.
5. A thinned long forecast shows a date for each point it shows.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools import series_io
from prophet_agent.tools.timesfm_tool import _run as run_forecast, observe

RID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


class _StubEngine:
    checkpoint = "stub-checkpoint"
    global_context = 16

    def forecast_batch(self, series_list, horizon):
        n = len(series_list)
        point = np.stack([np.full(horizon, float(np.asarray(x)[-1])) for x in series_list])
        q = np.tile(np.linspace(0, 8, 9), (n, horizon, 1))
        return Forecast(point, q)


@pytest.fixture()
def stub_engine(monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _StubEngine()))


def _continuous(n=40):
    return [10.0 + (i % 5) for i in range(n)]      # sells every period, so the median is the point


def test_default_result_states_the_band_is_nominal_80_and_not_calibrated(stub_engine):
    out = run_forecast({"values": _continuous(), "horizon": 3}, "k")
    band = out["config"]["band"]
    assert band["nominal"] == 0.8
    assert band["calibrated"] is False
    assert band["range"] == "10 to 90 percent"


def test_intermittent_result_also_states_the_band_is_not_calibrated(stub_engine):
    x = [0.0] * 20 + [4.0, 0.0, 0.0, 6.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 5.0]
    out = run_forecast({"values": x, "horizon": 3}, "k")
    assert out["config"]["band"]["calibrated"] is False
    assert "TSB" in out["config"]["band"]["basis"]


def test_a_one_point_series_is_still_forecast_and_is_flagged_as_short(stub_engine):
    out = run_forecast({"values": [7.0], "horizon": 3}, "k")
    assert len(out["point"]) == 3
    flag = out["config"]["history_short"]
    assert flag["points"] == 1 and flag["minimum"] == 8


def test_a_history_of_eight_points_is_not_flagged_as_short(stub_engine):
    out = run_forecast({"values": _continuous(8), "horizon": 3}, "k")
    assert "history_short" not in out["config"]


def test_a_horizon_above_one_output_patch_is_flagged(stub_engine):
    out = run_forecast({"values": _continuous(), "horizon": 100}, "k")
    check = out["config"]["horizon_check"]
    assert check["over_output_patch"] is True
    assert check["output_patch"] == 64


def test_a_horizon_of_one_output_patch_is_not_flagged(stub_engine):
    out = run_forecast({"values": _continuous(), "horizon": 64}, "k")
    assert "horizon_check" not in out["config"]


def test_a_thinned_long_forecast_shows_a_date_for_each_shown_point(stub_engine, tmp_path, monkeypatch):
    root = tmp_path / "sandbox"
    run = root / RID / "out"
    run.mkdir(parents=True)
    dates = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(300)]
    values = [float(10 + i % 7) for i in range(300)]
    (run / "series.json").write_text(json.dumps({"series": values, "dates": dates}), encoding="utf-8")
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", root)
    out = run_forecast({"source": {"run_id": RID, "file": "out/series.json"}, "horizon": 200}, "k")
    shown = observe(out)
    if "series" in shown:
        shown = next(iter(shown["series"].values()))
    assert len(shown["point"]) < 200                      # thinned
    assert len(shown["point_dates"]) == len(shown["point"])
    assert shown["point_dates"][0] == shown["window"]["first"]
    assert shown["point_dates"][-1] == shown["window"]["last"]
    future = _future(out)
    assert all(d in future for d in shown["point_dates"])


def _future(out):
    if "future_dates" in out:
        return out["future_dates"]
    return next(iter(out["series"].values()))["future_dates"]


def test_the_short_history_note_states_the_fact_without_naming_a_path():
    from pathlib import Path
    import prophet_agent.forecast.timesfm as _engine
    src = (Path(_engine.__file__).parents[1] / "tools" / "timesfm_tool.py").read_text()
    assert "than the controlled path needs" not in src
