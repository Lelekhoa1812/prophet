"""The window route serves the stored single-series backtests of a mission, one block per series (panels included)."""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools

WIN = {"origin": 56, "window_end": 59, "window_end_date": None, "timesfm_mase": 0.9, "best_baseline_mase": 1.2,
       "timesfm_wins": True, "coverage_80": 0.5}


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _store(service, mission_id, step, tool, result):
    with service.store._tx() as c:
        c.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, error, updated) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{mission_id}-{tool}-{step}", mission_id, step, tool, "{}", "done", json.dumps(result), None, time.time()))


def test_a_single_series_backtest_returns_its_windows(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("how good is the sales forecast")
    _store(service, mid, 2, "backtest_series", {"horizon": 4, "per_origin": [WIN], "best_baseline": "last_value"})
    rows = client.get(f"/api/missions/{mid}/backtests").json()
    assert [b["step"] for b in rows] == [2] and rows[0]["windows"][0]["origin"] == 56
    assert rows[0]["wins"] == 1 and rows[0]["best_baseline"] == "last_value"


def test_other_tools_and_results_without_windows_are_not_listed(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("compare stations")
    _store(service, mid, 1, "panel_backtest", {"per_entity": {}})
    _store(service, mid, 2, "backtest_series", {"horizon": 4})
    assert client.get(f"/api/missions/{mid}/backtests").json() == []


def test_an_unknown_mission_is_404(tmp_path):
    client, _ = _client(tmp_path)
    assert client.get("/api/missions/no-such-mission/backtests").status_code == 404
