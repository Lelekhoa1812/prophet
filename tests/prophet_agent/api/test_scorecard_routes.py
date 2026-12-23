"""The scorecard and forecast-watch routes: reads, adding and removing a watch, and the same-origin rule for writes.

Figures are synthetic. The source run is faked, and every file is written to a temporary folder.
"""
from __future__ import annotations

import json
import time

import numpy as np
from fastapi.testclient import TestClient

from prophet_agent.api import scorecard_routes
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.forecast.tracking import history_digest
from prophet_agent.tools import default_tools

HISTORY = [1.0, 2.0, 3.0]


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    app = create_app(service)
    scorecard_routes.add_routes(app, service, watch_path=tmp_path / "watches.json", scorecard_path=tmp_path / "score.json",
                                refresh_state_path=tmp_path / "refresh.json")
    return TestClient(app, base_url="http://127.0.0.1:8000"), service


def _store_forecast(service, mission_id, step, args):
    h = 4
    res = {"point": [5.0] * h, "quantiles": {"0.1": [4.0] * h, "0.5": [5.0] * h, "0.9": [6.0] * h},
           "future_dates": [f"2027-0{i + 1}-01" for i in range(h)], "history_length": len(HISTORY),
           "history_sha256": history_digest(HISTORY)}
    with service.store._tx() as c:
        c.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, error, updated) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{mission_id}-{step}", mission_id, step, "timesfm_forecast", json.dumps(args), "done", json.dumps(res),
                   None, time.time()))


def test_the_scorecard_route_says_when_nothing_has_been_scored(tmp_path):
    client, _ = _client(tmp_path)
    body = client.get("/api/scorecard").json()
    assert body["scored"] is False and body["targets"] == {}
    assert body["refresh"]["failures"] is None


def test_a_watch_is_added_listed_twice_harmlessly_and_removed(tmp_path, monkeypatch):
    client, service = _client(tmp_path)
    monkeypatch.setattr(scorecard_routes, "resolve_series", lambda args: [("series", np.asarray(HISTORY + [5.2], dtype=float))])
    mid = service.create("sales forecast")
    _store_forecast(service, mid, 2, {"source": {"run_id": "r1", "file": "series.json"}})
    r = client.post("/api/forecast-watches", json={"mission_id": mid, "step": 2})
    assert r.status_code == 200, r.text
    wid = r.json()["id"]
    assert client.post("/api/forecast-watches", json={"mission_id": mid, "step": 2}).json()["id"] == wid
    listed = client.get("/api/forecast-watches").json()
    assert len(listed) == 1 and listed[0]["state"] == "inside" and listed[0]["notice"]["state"] == "inside"
    assert client.delete(f"/api/forecast-watches/{wid}").json() == {"removed": 1}
    assert client.get("/api/forecast-watches").json() == []
    assert client.delete(f"/api/forecast-watches/{wid}").json() == {"removed": 0}


def test_a_watch_needs_a_mission_and_a_stored_forecast_at_that_step(tmp_path):
    client, service = _client(tmp_path)
    assert client.post("/api/forecast-watches", json={"mission_id": "nope", "step": 1}).status_code == 404
    mid = service.create("sales forecast")
    assert client.post("/api/forecast-watches", json={"mission_id": mid, "step": 7}).status_code == 404


def test_a_write_from_another_origin_is_refused(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    r = client.post("/api/forecast-watches", json={"mission_id": mid, "step": 1}, headers={"Origin": "https://elsewhere.example"})
    assert r.status_code == 403
