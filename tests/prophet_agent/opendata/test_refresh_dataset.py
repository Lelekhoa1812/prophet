"""Refresh of a stored open-data file: fetched again from its source as a new snapshot; the old file is kept; uploads and
unknown files are refused. The network is replaced as in test_opendata_store.py: nothing is sent."""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.datasets import DatasetStore
from prophet_agent.opendata import fetch, sources, store
from prophet_agent.research import netguard

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CSV_BYTES = (FIXTURES / "open_meteo_daily.csv").read_bytes()
PUBLIC = "93.184.216.34"
FORECAST = {"latitude": 52.52, "longitude": 13.41, "daily": "temperature_2m_max,precipitation_sum",
            "timezone": "Europe/Berlin", "forecast_days": 7}


@pytest.fixture
def served(monkeypatch):
    state = {"calls": 0, "status": 200, "body": CSV_BYTES}

    def handler(request):
        state["calls"] += 1
        return httpx.Response(state["status"], headers={"content-type": "text/csv"}, content=state["body"])

    monkeypatch.setattr(fetch, "open_client", lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler),
                                                                              follow_redirects=False))
    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: [PUBLIC])
    return state


def test_a_refresh_fetches_again_inside_the_reuse_window_and_keeps_the_old_file(served, tmp_path):
    datasets = DatasetStore(tmp_path / "datasets")
    old = store.download_to_dataset("open_meteo_forecast", FORECAST, datasets)
    old_bytes = datasets.path(old["id"]).read_bytes()
    fresh = store.refresh_dataset(datasets, old["id"])
    assert served["calls"] == 2, "the refresh went to the source even though the stored copy was recent"
    assert fresh["id"] != old["id"] and fresh["refreshed_from"] == old["id"]
    assert fresh["provenance"]["url"] == old["provenance"]["url"], "the same request is sent again"
    assert fresh["provenance"]["params"] == old["provenance"]["params"]
    assert datasets.path(old["id"]).read_bytes() == old_bytes, "the old snapshot is not changed"
    on_disk = json.loads((datasets.root / old["id"] / "meta.json").read_text(encoding="utf-8"))
    assert on_disk == {k: v for k, v in old.items() if k != "preview"}, "the stored metadata of the old file is unchanged"


def test_an_uploaded_file_has_no_source_and_is_refused(tmp_path):
    datasets = DatasetStore(tmp_path / "datasets")
    upload = datasets.add("rates.csv", b"date,rate\n2026-12-01,4.35\n")
    with pytest.raises(store.NotRefreshable, match="upload a new copy"):
        store.refresh_dataset(datasets, upload["id"])


def test_an_unknown_file_is_not_found(tmp_path):
    with pytest.raises(KeyError):
        store.refresh_dataset(DatasetStore(tmp_path / "datasets"), "0" * 32)


def test_the_refresh_route_returns_the_new_snapshot(served, tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda model=None: None, [])
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    old = store.download_to_dataset("open_meteo_forecast", FORECAST, service.datasets)
    res = client.post(f"/api/datasets/{old['id']}/refresh")
    assert res.status_code == 201
    assert res.json()["refreshed_from"] == old["id"] and res.json()["id"] != old["id"]


def test_the_refresh_route_refuses_an_upload_and_an_unknown_file(tmp_path, served):
    service = MissionService(tmp_path / "api.sqlite", lambda model=None: None, [])
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    upload = service.datasets.add("rates.csv", b"date,rate\n2026-12-01,4.35\n")
    assert client.post(f"/api/datasets/{upload['id']}/refresh").status_code == 409
    assert client.post(f"/api/datasets/{'0' * 32}/refresh").status_code == 404
    assert served["calls"] == 0, "a refused refresh sends nothing"


def test_a_source_that_does_not_answer_is_reported_and_the_old_file_stays(served, tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda model=None: None, [])
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    old = store.download_to_dataset("open_meteo_forecast", FORECAST, service.datasets)
    served["status"] = 500
    res = client.post(f"/api/datasets/{old['id']}/refresh")
    assert res.status_code == 502 and "did not answer" in res.json()["detail"]
    assert [m["id"] for m in service.datasets.list()] == [old["id"]]


def test_the_stored_parameters_are_a_fixed_point_of_normalise():
    once = sources.normalise("open_meteo_forecast", FORECAST)
    assert sources.normalise("open_meteo_forecast", once) == once


def test_a_run_lists_the_files_it_fetched_and_which_can_be_refreshed(served, tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda model=None: None, [])
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    mid = service.store.create_mission("Forecast", {})
    got = store.download_to_dataset("open_meteo_forecast", FORECAST, service.datasets)
    upload = service.datasets.add("rates.csv", b"date,rate\n2026-12-01,4.35\n")
    service.store.tool_start(mid, 1, "download_open_data", {"source": "open_meteo_forecast"}, "k1")
    service.store.tool_set("k1", "done", result={"dataset_id": got["id"], "name": got["name"]})
    service.store.tool_start(mid, 2, "download_open_data", {"source": "open_meteo_forecast"}, "k2")
    service.store.tool_set("k2", "done", result={"dataset_id": got["id"], "name": got["name"]})
    fetched = client.get(f"/api/missions/{mid}/fetched").json()["fetched"]
    assert [f["id"] for f in fetched] == [got["id"]], "a file listed once, and an upload is not listed"
    assert fetched[0]["source"] == "open_meteo_forecast" and fetched[0]["refreshable"] is True
    assert upload["id"] not in [f["id"] for f in fetched]
    assert client.get("/api/missions/0000/fetched").status_code == 404
