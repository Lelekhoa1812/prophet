"""The adjustment ledger written from a scenario forecast (Mission 11, M11-8). Figures are synthetic."""
import json

from prophet_agent.forecast import overlay
from prophet_agent.runtime import overlay_record


def _history(run_id):
    return [{"kind": "tool", "tool": "scenario_forecast",
             "full": {"pack": run_id, "forecast": {"future_dates": ["2027-01-01", "2027-02-01"], "point": [10.5, 11.5]},
                      "scenarios": [{"name": "A", "probability": 0.4, "probability_source": "judgement", "evidence": "x",
                                     "last_shift": 1.0}]}}]


def test_a_scenario_forecast_is_ledgered_once_and_scoreable(tmp_path, monkeypatch):
    pack = "b" * 32
    monkeypatch.setattr("prophet_agent.tools.fundamentals_tool._pack_input", lambda rid: {"point": [10.0, 10.0]})
    path = tmp_path / "ledger.jsonl"
    row = overlay_record.record(_history(pack), "GOLD", "2026-11-30", path)
    assert row and row["direction"] == "up" and row["adjusted"] == [10.5, 11.5] and row["base"] == [10.0, 10.0]
    assert overlay_record.record(_history(pack), "GOLD", "2026-11-30", path) is None          # once per pack
    led = overlay.Ledger(path)
    out = led.score("GOLD", {"2027-01-01": 10.6, "2027-02-01": 11.4}, "2027-03-01")
    assert out and out[0]["helped"] is True and led.scored("GOLD")["up"] == (1, 1)
    assert overlay_record.record([], "GOLD", "2026-11-30", path) is None
    json.loads(path.read_text().splitlines()[0])
