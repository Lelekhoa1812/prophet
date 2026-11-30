"""The live track record: delivered forecasts are written once and scored against observations. Figures are synthetic."""
from prophet_agent.runtime import track_record


def _history():
    rows = [{"date": "2027-01-01", "median": 10.0, "q10": 9.0, "q90": 11.0}, {"date": "2027-02-01", "median": 11.0, "q10": 10.0, "q90": 12.0}]
    return [{"kind": "tool", "tool": "scenario_forecast", "result": {"table": rows, "pack": "c" * 32}, "args": {}}]


def test_a_delivered_forecast_is_recorded_once_and_scored(tmp_path, monkeypatch):
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input",
                        lambda rid: {"future_dates": ["2027-01-01", "2027-02-01"], "point": [9.5, 10.5], "q10": [8, 9], "q90": [11, 12]})
    path = tmp_path / "f.jsonl"
    row = track_record.record(_history(), "GOLD", "2026-12-01", path)
    assert row and len(row["rows"]) == 2 and row["base_rows"][0]["point"] == 9.5
    assert track_record.record(_history(), "GOLD", "2026-12-01", path) is None
    out = track_record.score({"GOLD": {"2027-01": 10.4, "2027-02": 13.0}}, path)
    b = out["GOLD"]["1-3"]
    assert b["n"] == 2 and b["coverage"] == 0.5 and abs(b["mae"] - 1.2) < 1e-9
    assert b["base_mae"] is not None and b["interval_score"] > 0
    assert track_record.score({}, path) == {}
