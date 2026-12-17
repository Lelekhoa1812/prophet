"""The drift route checks a stored timesfm_forecast against actuals the person supplies, step by step."""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _store(service, mission_id, step, tool, result):
    with service.store._tx() as c:
        c.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, error, updated) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{mission_id}-{tool}-{step}", mission_id, step, tool, "{}", "done", json.dumps(result), None, time.time()))


def _forecast(h=20):
    return {"point": [5.0] * h, "quantiles": {"0.1": [4.0] * h, "0.5": [5.0] * h, "0.9": [6.0] * h}}


def test_a_check_against_a_stored_forecast_returns_the_verdict(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 2, "timesfm_forecast", _forecast())
    actuals = [10.0] * 9 + [5.0] * 11
    r = client.post(f"/api/missions/{mid}/drift", json={"step": 2, "actuals": actuals})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "too_narrow" and body["matured"] == 20 and body["breaches"] == 9


def test_a_step_with_no_stored_forecast_is_404(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    r = client.post(f"/api/missions/{mid}/drift", json={"step": 5, "actuals": [5.0]})
    assert r.status_code == 404


def test_lumpy_demand_is_refused_because_its_band_sits_on_a_median(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("spares demand")
    _store(service, mid, 1, "timesfm_forecast", {**_forecast(), "median_point": [0.0] * 20})
    r = client.post(f"/api/missions/{mid}/drift", json={"step": 1, "actuals": [0.0] * 20})
    assert r.status_code == 422


def test_more_actuals_than_the_horizon_is_refused(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, "timesfm_forecast", _forecast(4))
    r = client.post(f"/api/missions/{mid}/drift", json={"step": 1, "actuals": [5.0] * 5})
    assert r.status_code == 422


def test_non_numeric_actuals_and_an_unknown_mission_are_refused(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, "timesfm_forecast", _forecast(4))
    assert client.post(f"/api/missions/{mid}/drift", json={"step": 1, "actuals": ["x"]}).status_code == 422
    assert client.post("/api/missions/no-such-mission/drift", json={"step": 1, "actuals": [5.0]}).status_code == 404


def test_the_list_shows_each_stored_forecast_and_whether_it_can_be_checked(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, "timesfm_forecast", _forecast(20))
    _store(service, mid, 2, "timesfm_forecast", {**_forecast(20), "median_point": [0.0] * 20})
    _store(service, mid, 3, "timesfm_forecast", {"point": [5.0] * 4})
    r = client.get(f"/api/missions/{mid}/forecasts")
    assert r.status_code == 200, r.text
    by_step = {f["step"]: f for f in r.json()}
    assert set(by_step) == {1, 2, 3}
    assert by_step[1]["checkable"] is True and by_step[1]["horizon"] == 20 and by_step[1]["reason"] is None
    assert by_step[2]["checkable"] is False and "lumpy" in by_step[2]["reason"]
    assert by_step[3]["checkable"] is False and "band" in by_step[3]["reason"]


def test_the_list_for_an_unknown_mission_is_404_and_an_empty_one_is_empty(tmp_path):
    client, service = _client(tmp_path)
    assert client.get("/api/missions/no-such-mission/forecasts").status_code == 404
    mid = service.create("nothing run yet")
    assert client.get(f"/api/missions/{mid}/forecasts").json() == []


def test_a_nan_actual_is_refused_not_counted_as_not_yet_happened(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, "timesfm_forecast", _forecast(4))
    r = client.post(f"/api/missions/{mid}/drift", content=b'{"step":1,"actuals":[NaN,5.0,5.0,5.0]}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 422
