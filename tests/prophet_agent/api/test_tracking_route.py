"""GET /api/missions/{id}/drift/tracked re-reads each stored forecast's source run and checks the actuals that arrived since.
The run folder is a temp folder; no model or provider is called."""
from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.forecast.tracking import history_digest
from prophet_agent.tools import default_tools
from prophet_agent.tools import series_io

RID = "b" * 32


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def _store(service, mid, step, tool, result, args):
    with service.store._tx() as c:
        c.execute("INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, error, updated) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (f"{mid}-{tool}-{step}", mid, step, tool, json.dumps(args), "done", json.dumps(result), None, time.time()))


def _run_folder(root, series):
    out = root / RID / "out"
    out.mkdir(parents=True)
    (out / "series.json").write_text(json.dumps({"series": series}))


def _forecast(history, h=4, extra=None):
    res = {"point": [5.0] * h, "quantiles": {"0.1": [4.0] * h, "0.5": [5.0] * h, "0.9": [6.0] * h},
           "history_length": len(history), "history_sha256": history_digest(history),
           "last_observed": {"value": history[-1]}}
    return {**res, **(extra or {})}


def _source_args(h=4):
    return {"source": {"run_id": RID, "file": "out/series.json"}, "horizon": h}


def test_arrived_actuals_in_the_source_run_are_tracked_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    history = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    _run_folder(tmp_path, history + [10.0, 11.0, 12.0])        # three values arrived after the history
    client, service = _client(tmp_path)
    mid = service.create("sales forecast")
    _store(service, mid, 1, "timesfm_forecast", _forecast(history), _source_args())
    r = client.get(f"/api/missions/{mid}/drift/tracked")
    assert r.status_code == 200, r.text
    (item,) = r.json()
    assert item["step"] == 1 and item["tracked"] is True and item["new_steps"] == 3
    assert item["drift"]["matured"] == 3 and item["drift"]["verdict"] == "too_early"


def test_a_forecast_typed_in_inline_is_listed_as_not_tracked(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    client, service = _client(tmp_path)
    mid = service.create("typed forecast")
    _store(service, mid, 1, "timesfm_forecast", _forecast([1.0, 2.0]), {"values": [1.0, 2.0], "horizon": 4})
    (item,) = client.get(f"/api/missions/{mid}/drift/tracked").json()
    assert item["tracked"] is False and "no source run" in item["reason"] and item["drift"] is None


def test_a_revised_source_is_not_tracked(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    history = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    _run_folder(tmp_path, [1.0, 2.0, 3.0, 4.0, 5.0, 60.0, 10.0, 11.0])   # the history's last value was rewritten
    client, service = _client(tmp_path)
    mid = service.create("revised source")
    _store(service, mid, 1, "timesfm_forecast", _forecast(history), _source_args())
    (item,) = client.get(f"/api/missions/{mid}/drift/tracked").json()
    assert item["tracked"] is False and "changed" in item["reason"]


def test_a_source_run_that_has_gone_is_reported_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    client, service = _client(tmp_path)
    mid = service.create("gone source")
    _store(service, mid, 1, "timesfm_forecast", _forecast([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]), _source_args())
    r = client.get(f"/api/missions/{mid}/drift/tracked")
    assert r.status_code == 200
    (item,) = r.json()
    assert item["tracked"] is False and "could not be read" in item["reason"]


def test_an_unknown_mission_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    client, _ = _client(tmp_path)
    assert client.get("/api/missions/no-such-mission/drift/tracked").status_code == 404


def test_a_revision_earlier_in_the_source_is_not_tracked(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    history = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    _run_folder(tmp_path, [1.0, 99.0, 3.0, 4.0, 5.0, 6.0, 10.0, 11.0])   # first value rewritten; last matches
    client, service = _client(tmp_path)
    mid = service.create("earlier revision")
    _store(service, mid, 1, "timesfm_forecast", _forecast(history), _source_args())
    (item,) = client.get(f"/api/missions/{mid}/drift/tracked").json()
    assert item["tracked"] is False and "changed" in item["reason"]


def test_a_source_with_a_missing_value_among_the_new_points_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path)
    history = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    (tmp_path / RID / "out").mkdir(parents=True)
    (tmp_path / RID / "out" / "series.json").write_text('{"series": [1, 2, 3, 4, 5, 6, 7, NaN]}')
    client, service = _client(tmp_path)
    mid = service.create("gap in source")
    _store(service, mid, 1, "timesfm_forecast", _forecast(history), _source_args())
    (item,) = client.get(f"/api/missions/{mid}/drift/tracked").json()
    assert item["tracked"] is False and "non-finite" in item["reason"]
    assert "removed" not in item["reason"]
