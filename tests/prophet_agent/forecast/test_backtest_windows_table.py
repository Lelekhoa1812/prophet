"""Every test window of a backtest is available as a table: one row per window and step, with the cutoff date, the target date,
the actual value, TimesFM's centre, its 10 and 90 percent range and the best simple rule's forecast.

The engine is a fake that forecasts from the known future (as in test_per_origin_detail.py), so the table can be checked
against the arrays it is built from. The tool test runs the sandbox; it does not load the TimesFM model."""
from __future__ import annotations

import csv
import json

import numpy as np
import pytest

from prophet_agent.forecast import rolling as R
from prophet_agent.forecast import timesfm as TF
from prophet_agent.forecast.types import Forecast
from prophet_agent.sandbox.runner import SANDBOX_ROOT
from prophet_agent.tools import data_tools as D


class _PerfectEngine:
    def __init__(self, x):
        self.x = np.asarray(x, dtype=float)

    def forecast_batch(self, contexts, horizon):
        point = np.stack([self.x[len(ctx):len(ctx) + horizon] for ctx in contexts])
        return Forecast(point, np.repeat(point[..., None], 9, axis=-1))


def _alternating(n=60):
    return np.where(np.arange(n) % 2 == 0, 90.0, 110.0)


def _dates(n):
    return [str(np.datetime64("2026-01-01", "D") + np.timedelta64(i, "D")) for i in range(n)]


def test_each_window_and_step_is_a_row_with_its_dates_and_values():
    x = _alternating()
    rows: list[dict] = []
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_PerfectEngine(x), control=None, dates=_dates(len(x)),
                             window_table=rows)
    assert len(rows) == out["origins"] * 4 == 24
    assert [r["window"] for r in rows] == [w for w in range(1, 7) for _ in range(4)]
    assert [r["step"] for r in rows] == [1, 2, 3, 4] * 6
    dates = _dates(len(x))
    for r in rows:
        o, s = r["origin"], r["step"]
        assert r["cutoff_date"] == dates[o - 1]                  # the last point the forecast could see
        assert r["target_date"] == dates[o + s - 1]
        assert r["actual"] == pytest.approx(x[o + s - 1])
        assert r["forecast"] == pytest.approx(x[o + s - 1])   # the perfect engine
        assert r["lower_10"] <= r["forecast"] <= r["upper_90"]


def test_the_best_rule_forecast_is_given_beside_its_name():
    x = _alternating()
    rows: list[dict] = []
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_PerfectEngine(x), control=None, window_table=rows)
    assert out.get("best_baseline") is not None
    for r in rows:
        assert r["best_rule"] == out["best_baseline"]
        assert np.isfinite(r["best_rule_forecast"])
        if r["best_rule"] == "naive":
            assert r["best_rule_forecast"] == pytest.approx(x[r["origin"] - 1])


def test_without_a_table_the_backtest_result_is_unchanged():
    x = _alternating()
    out = R.rolling_backtest(x, 4, n_origins=6, season=1, engine=_PerfectEngine(x), control=None)
    assert "window_table" not in out and len(out["per_origin"]) == 6


def test_the_backtest_tool_writes_the_table_to_its_run_folder_and_keeps_rows_out_of_the_result(monkeypatch):
    x = _alternating()
    monkeypatch.setattr(TF.TimesFMEngine, "get", classmethod(lambda cls: _PerfectEngine(x)))
    out = D._backtest({"values": x.tolist(), "horizon": 4, "n_origins": 6, "season": 1, "price": False}, "k")
    assert out["windows_file"] == "out/backtest_windows.csv"
    folder = SANDBOX_ROOT / out["run_id"]
    with (folder / "out" / "backtest_windows.csv").open(newline="", encoding="utf-8") as fh:
        table = list(csv.DictReader(fh))
    assert len(table) == 24 and table[0]["window"] == "1" and table[-1]["step"] == "4"
    assert {"cutoff_date", "target_date", "actual", "forecast", "lower_10", "upper_90",
            "best_rule", "best_rule_forecast"} <= set(table[0])
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert "out/backtest_windows.csv" in [item["path"] for item in manifest["outputs"]]
    # The rows stay out of what the model sees: no list in the result is as long as the table.
    assert not any(isinstance(v, list) and len(v) >= 24 for v in out.values())
    assert "window_rows" not in out and "window_table" not in out


def test_a_panel_writes_one_table_with_a_series_column(monkeypatch):
    x = _alternating()
    monkeypatch.setattr(TF.TimesFMEngine, "get", classmethod(lambda cls: _PerfectEngine(x)))
    monkeypatch.setattr(D, "resolve_series", lambda args: [("north", x), ("south", x)])     # a saved two-series panel
    calls = []
    real = D.run_python
    monkeypatch.setattr(D, "run_python", lambda *a, **k: calls.append(1) or real(*a, **k))
    out = D._backtest({"horizon": 4, "n_origins": 6, "season": 1, "price": False}, "k")
    assert len(calls) == 1 and out["windows_file"] == "out/backtest_windows.csv"
    with (SANDBOX_ROOT / out["run_id"] / "out" / "backtest_windows.csv").open(newline="", encoding="utf-8") as fh:
        table = list(csv.DictReader(fh))
    assert len(table) == 48 and {r["series"] for r in table} == {"north", "south"}
    assert all("windows_file" not in r for r in out["series"].values())


def test_intermittent_demand_is_not_labelled_as_timesfm():
    x = np.zeros(80)
    x[::5] = 7.0
    rows: list[dict] = []
    R.rolling_backtest(x, 3, n_origins=4, season=1, engine=_PerfectEngine(x), control=None, window_table=rows)
    assert rows and all(r["centre_basis"].startswith("TSB") for r in rows)
    assert not any(key.startswith("timesfm") for r in rows for key in r)
