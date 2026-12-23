"""Validation answers and typed bodies (round 7, item 5).

A validation error answers {"detail": "<words>"} as API.md promises, not FastAPI's list of error objects. Untyped body routes
refuse a value of the wrong type instead of coercing it ("false" is not true). Zip downloads are capped (413) and streamed
from a temporary file.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api import app as app_module
from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


@pytest.fixture()
def env(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    yield client, service
    service.close()


def _words(r):
    assert r.status_code == 422
    body = r.json()
    assert set(body) == {"detail"} and isinstance(body["detail"], str) and body["detail"]
    return body["detail"]


def test_a_validation_error_is_a_string_detail(env):
    client, _ = env
    r = client.post("/api/missions", json={"goal": 12})
    assert "goal" in _words(r)


def test_a_bad_query_value_is_a_string_detail(env):
    client, _ = env
    _words(client.get("/api/search", params={"limit": "many"}))


def test_search_query_is_capped_at_200_characters(env):
    client, _ = env
    assert client.get("/api/search", params={"q": "a" * 200}).status_code == 200
    _words(client.get("/api/search", params={"q": "a" * 201}))


def test_a_prompt_used_flag_must_be_a_real_boolean(env):
    client, _ = env
    pid = client.post("/api/prompts", json={"title": "t", "body": "hello there"}).json()["id"]
    _words(client.patch(f"/api/prompts/{pid}", json={"used": "false"}))
    _words(client.patch(f"/api/prompts/{pid}", json={"used": 1}))
    assert client.patch(f"/api/prompts/{pid}", json={"used": False}).status_code == 200


def test_a_prompt_title_must_be_text(env):
    client, _ = env
    _words(client.post("/api/prompts", json={"title": 5, "body": "hello there"}))


def test_a_flag_quote_must_be_text(env):
    client, _ = env
    _words(client.post("/api/missions/0123456789abcdef0123456789abcdef/flags", json={"quote": 123}))


def test_a_feedback_rating_must_be_text(env):
    client, _ = env
    _words(client.post("/api/missions/0123456789abcdef0123456789abcdef/feedback", json={"rating": 5}))


def test_a_note_text_must_be_text(env):
    client, _ = env
    _words(client.post("/api/missions/0123456789abcdef0123456789abcdef/notes", json={"text": ["x"]}))


def test_a_zip_download_over_the_cap_is_413(env, monkeypatch):
    client, _ = env
    nid = client.post("/api/notebooks", json={"title": "zip"}).json()["id"]
    monkeypatch.setattr(app_module, "ZIP_MAX_BYTES", 10)
    r = client.get(f"/api/notebooks/{nid}/data")
    assert r.status_code == 413
    assert isinstance(r.json()["detail"], str)


def test_a_zip_download_is_streamed_as_an_attachment(env):
    client, _ = env
    nid = client.post("/api/notebooks", json={"title": "zip ok"}).json()["id"]
    r = client.get(f"/api/notebooks/{nid}/data")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    assert r.content[:2] == b"PK"


def test_the_zip_temporary_file_is_removed_after_the_response(env, monkeypatch, tmp_path):
    client, _ = env
    nid = client.post("/api/notebooks", json={"title": "tmp"}).json()["id"]
    made = []
    real = app_module.tempfile.mkstemp

    def spy(*a, **k):
        fd, path = real(*a, **k)
        made.append(path)
        return fd, path

    monkeypatch.setattr(app_module.tempfile, "mkstemp", spy)
    assert client.get(f"/api/notebooks/{nid}/data").status_code == 200
    import os
    assert made and not any(os.path.exists(p) for p in made)
