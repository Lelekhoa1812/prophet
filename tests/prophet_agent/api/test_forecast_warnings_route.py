"""The stored-forecasts route passes on what was wrong with each forecast's history, so the console can show it."""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools

ISSUE = "the last 4 values are identical: a filled stretch, not a measurement; check the source before reading the forecast"


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _store(service, mission_id, step, result):
    with service.store._tx() as c:
        c.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, error, updated) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{mission_id}-timesfm_forecast-{step}", mission_id, step, "timesfm_forecast", "{}", "done",
                   json.dumps(result), None, time.time()))


def _forecast(h=20):
    return {"point": [5.0] * h, "quantiles": {"0.1": [4.0] * h, "0.5": [5.0] * h, "0.9": [6.0] * h}}


def test_a_forecast_from_a_suspect_history_lists_its_warnings(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, {**_forecast(), "data_quality": {"verdict": "warnings", "issues": [ISSUE]}})
    rows = client.get(f"/api/missions/{mid}/forecasts").json()
    assert rows == [{"step": 1, "source": "timesfm", "horizon": 20, "checkable": True, "reason": None, "data_quality": [ISSUE]}]


def test_a_clean_forecast_and_one_stored_before_the_profile_have_no_warnings(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, {**_forecast(), "data_quality": {"verdict": "ok", "issues": []}})
    _store(service, mid, 2, _forecast())
    rows = {r["step"]: r["data_quality"] for r in client.get(f"/api/missions/{mid}/forecasts").json()}
    assert rows == {1: [], 2: []}
