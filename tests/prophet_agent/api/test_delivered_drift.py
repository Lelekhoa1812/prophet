"""The drift check reads the delivered forecast (forecast_report, band nested under forecast) first, and the raw
timesfm_forecast only for a step with no delivered band. Real store: 27 forecasting missions hold a forecast_report and
none holds a timesfm_forecast, so the panel was empty until this reader."""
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


def _store(service, mission_id, step, tool, result, *, updated=None, args=None):
    with service.store._tx() as c:
        c.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, error, updated) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{mission_id}-{tool}-{step}-{time.time_ns()}", mission_id, step, tool, json.dumps(args or {}), "done",
                   json.dumps(result), None, updated if updated is not None else time.time()))


def _band(h=12, centre=5.0):
    return {"point": [centre] * h, "quantiles": {"0.1": [centre - 1] * h, "0.5": [centre] * h, "0.9": [centre + 1] * h}}


def _delivered(h=12, centre=5.0):
    """The shape of a stored forecast_report: the band nested under forecast, next to the files and manifest."""
    return {"run_id": "r1", "files": [], "manifest": {}, "forecast": _band(h, centre)}


def test_a_delivered_forecast_is_listed_with_its_source_and_is_checkable(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("gold forecast")
    _store(service, mid, 126, "forecast_report", _delivered())
    rows = client.get(f"/api/missions/{mid}/forecasts").json()
    assert rows == [{"step": 126, "source": "delivered", "horizon": 12, "checkable": True, "reason": None, "data_quality": []}]


def test_the_drift_check_reads_the_delivered_band_at_its_step(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("gold forecast")
    _store(service, mid, 126, "forecast_report", _delivered())
    r = client.post(f"/api/missions/{mid}/drift", json={"step": 126, "actuals": [5.0] * 12})
    assert r.status_code == 200, r.text
    assert r.json()["breaches"] == 0 and r.json()["matured"] == 12


def test_the_delivered_forecast_beats_timesfm_at_the_same_step(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("gold forecast")
    _store(service, mid, 7, "timesfm_forecast", _band(centre=100.0))
    _store(service, mid, 7, "forecast_report", _delivered(centre=5.0), updated=time.time() + 60)
    rows = client.get(f"/api/missions/{mid}/forecasts").json()
    assert [(r["step"], r["source"]) for r in rows] == [(7, "delivered")]
    # The band checked is the delivered one (centre 5), not TimesFM's (centre 100): the actuals of 5 sit inside it.
    assert client.post(f"/api/missions/{mid}/drift", json={"step": 7, "actuals": [5.0] * 12}).json()["breaches"] == 0


def test_timesfm_is_the_fallback_for_a_step_with_no_delivered_band(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 2, "timesfm_forecast", _band())
    _store(service, mid, 9, "forecast_report", _delivered())
    rows = client.get(f"/api/missions/{mid}/forecasts").json()
    assert [(r["step"], r["source"]) for r in rows] == [(2, "timesfm"), (9, "delivered")]
    assert client.post(f"/api/missions/{mid}/drift", json={"step": 2, "actuals": [5.0] * 12}).status_code == 200


def test_a_forecast_report_without_the_nested_band_is_skipped(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("older run")
    _store(service, mid, 4, "forecast_report", {"run_id": "old", "files": []})
    assert client.get(f"/api/missions/{mid}/forecasts").json() == []
    assert client.post(f"/api/missions/{mid}/drift", json={"step": 4, "actuals": [5.0]}).status_code == 404


def test_the_newest_delivered_result_for_a_step_wins(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("gold forecast")
    _store(service, mid, 3, "forecast_report", _delivered(centre=5.0), updated=1000.0)
    _store(service, mid, 3, "forecast_report", _delivered(centre=50.0), updated=2000.0)
    rows = client.get(f"/api/missions/{mid}/forecasts").json()
    assert len(rows) == 1 and rows[0]["source"] == "delivered"
    # Actuals of 5 sit below the newer band (centre 50), so the check runs against the newer forecast.
    body = client.post(f"/api/missions/{mid}/drift", json={"step": 3, "actuals": [5.0] * 12}).json()
    assert body["breaches"] == 12


def test_the_tracked_route_labels_each_forecast_with_its_source(tmp_path):
    client, service = _client(tmp_path)
    mid = service.create("gold forecast")
    _store(service, mid, 126, "forecast_report", _delivered())
    _store(service, mid, 5, "timesfm_forecast", _band())
    rows = client.get(f"/api/missions/{mid}/drift/tracked").json()
    assert [(r["step"], r["source"]) for r in rows] == [(5, "timesfm"), (126, "delivered")]
    # Typed-in forecasts have no source run, so they are reported, not tracked.
    assert all(r["tracked"] is False and r["reason"] for r in rows)
