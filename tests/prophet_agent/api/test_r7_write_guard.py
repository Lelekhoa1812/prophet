"""Browser writes come only from the console's own origins (round 7, item 1).

Allowed: http on 127.0.0.1 or localhost on port 8010, on port 5173 only when PROPHET_CONSOLE_DEV=1 (the Vite dev server),
the origin equal to the request's own Host, and any origin in
PROPHET_ALLOWED_ORIGINS. A request with no Origin header (scripts, the panel loop, curl) is always allowed. A JSON write
route refuses a body whose content type is not JSON; the raw upload routes are exempt.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("PROPHET_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("PROPHET_CONSOLE_DEV", raising=False)
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000")


def _create(client, origin=None, **extra):
    headers = {"origin": origin} if origin is not None else {}
    headers.update(extra)
    return client.post("/api/notebooks", json={"title": "guard"}, headers=headers)


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8010", "http://localhost:8010"])
def test_the_api_port_is_accepted_by_default(client, origin):
    assert _create(client, origin).status_code == 201


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_the_vite_port_is_refused_unless_console_dev_is_set(client, origin):
    """Any local page on port 5173 could otherwise wipe the data (audit F-01), so the dev port is opt-in."""
    before = client.get("/api/notebooks").json()
    assert _create(client, origin).status_code == 403
    assert client.get("/api/notebooks").json() == before


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:5173"])
def test_the_vite_port_is_accepted_when_console_dev_is_one(client, monkeypatch, origin):
    monkeypatch.setenv("PROPHET_CONSOLE_DEV", "1")
    assert _create(client, origin).status_code == 201


def test_console_dev_other_than_one_does_not_open_the_vite_port(client, monkeypatch):
    monkeypatch.setenv("PROPHET_CONSOLE_DEV", "true")
    assert _create(client, "http://localhost:5173").status_code == 403


@pytest.mark.parametrize("origin", ["http://localhost:9999", "http://127.0.0.1:5174", "http://localhost",
                                    "https://localhost:5173", "http://evil.example:5173", "null",
                                    "http://127.0.0.1.evil.example:5173"])
def test_other_origins_are_refused_and_nothing_is_written(client, origin):
    before = client.get("/api/notebooks").json()
    r = _create(client, origin)
    assert r.status_code == 403
    assert client.get("/api/notebooks").json() == before


def test_the_requests_own_host_is_an_allowed_origin(client):
    r = client.post("/api/notebooks", json={"title": "same host"},
                    headers={"host": "127.0.0.1:9999", "origin": "http://127.0.0.1:9999"})
    assert r.status_code == 201


def test_a_request_with_no_origin_header_still_works(client):
    assert client.post("/api/notebooks", json={"title": "script"}).status_code == 201


def test_allowed_origins_from_the_environment_are_accepted(client, monkeypatch):
    monkeypatch.setenv("PROPHET_ALLOWED_ORIGINS", " https://console.example.test:8443 , http://127.0.0.1:5180 ")
    assert _create(client, "https://console.example.test:8443").status_code == 201
    assert _create(client, "http://127.0.0.1:5180").status_code == 201
    assert _create(client, "https://other.example.test:8443").status_code == 403


def test_the_environment_list_is_read_at_each_request(client, monkeypatch):
    assert _create(client, "http://localhost:6000").status_code == 403
    monkeypatch.setenv("PROPHET_ALLOWED_ORIGINS", "http://localhost:6000")
    assert _create(client, "http://localhost:6000").status_code == 201


def test_a_json_write_with_a_plain_text_body_is_refused(client):
    r = client.post("/api/notebooks", content=b'{"title": "text"}', headers={"content-type": "text/plain"})
    assert r.status_code == 415
    assert isinstance(r.json()["detail"], str)


def test_a_json_write_with_a_form_body_is_refused(client):
    r = client.post("/api/notebooks", data={"title": "form"})
    assert r.status_code == 415


def test_a_body_with_no_content_type_is_refused(client):
    r = client.post("/api/notebooks", content=b'{"title": "untyped"}')
    assert r.status_code == 415


def test_json_with_a_charset_is_accepted(client):
    r = client.post("/api/notebooks", content=b'{"title": "charset"}',
                    headers={"content-type": "application/json; charset=utf-8"})
    assert r.status_code == 201


def test_a_write_with_no_body_needs_no_content_type(client):
    nid = _create(client).json()["id"]
    assert client.delete(f"/api/notebooks/{nid}").status_code == 200


def test_the_raw_upload_routes_are_exempt_from_the_json_rule(client):
    r = client.post("/api/datasets", content=b"a,b\n1,2\n",
                    headers={"content-type": "application/octet-stream", "x-file-name": "t.csv"})
    assert r.status_code != 415
