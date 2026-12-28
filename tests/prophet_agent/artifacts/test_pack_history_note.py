"""The forecast pack names the series source and prints the short-history note."""
from __future__ import annotations

import json
from pathlib import Path

from prophet_agent.artifacts import build_forecast_pack


def test_the_pack_chart_does_not_call_an_unrecorded_series_your_data():
    history = [10 + (i % 7) * 0.5 for i in range(24)]
    point = [12.0 + 0.1 * i for i in range(6)]
    note = "History is too short to backtest 6 steps; the forecast is unscored."
    res = build_forecast_pack(
        history=history, point=point, q10=[p - 2 for p in point], q90=[p + 2 for p in point],
        title="Short history forecast (synthetic)", note="Synthetic data.",
        history_note=note, history_label="source not recorded",
    )
    assert res.ok, res.stderr
    payload = json.loads((Path(res.workdir) / "data" / "input.json").read_text(encoding="utf-8"))
    assert payload.get("history_note") == note
    assert payload.get("history_label") == "source not recorded"
    svg = (Path(res.workdir) / "out" / "forecast.svg").read_text(encoding="utf-8")
    assert "Your data" not in svg
    assert "source not recorded" in svg.lower() or "Source not recorded" in svg
    assert "too short" in svg.lower() or note in svg
