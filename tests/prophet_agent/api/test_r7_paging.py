"""Paging on GET notebooks, datasets and notebook turns (round 7, item 2).

These three routes return a bare JSON list today, so the body stays a list and the next offset goes in the X-Next-Offset
header. The header is present only when another page exists. limit defaults to 50 and is clamped to 1..200.
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


@pytest.fixture()
def env(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    yield client, service
    service.close()


def _notebooks(client, n):
    return [client.post("/api/notebooks", json={"title": f"nb {i}"}).json()["id"] for i in range(n)]


def test_notebooks_are_paged_with_a_header_and_a_list_body(env):
    client, _ = env
    _notebooks(client, 5)
    first = client.get("/api/notebooks", params={"limit": 2})
    assert first.status_code == 200 and isinstance(first.json(), list) and len(first.json()) == 2
    assert first.headers["x-next-offset"] == "2"
    second = client.get("/api/notebooks", params={"limit": 2, "offset": 2})
    assert len(second.json()) == 2 and second.headers["x-next-offset"] == "4"
    last = client.get("/api/notebooks", params={"limit": 2, "offset": 4})
    assert len(last.json()) == 1 and "x-next-offset" not in last.headers


def test_pages_do_not_overlap_and_cover_every_notebook(env):
    client, _ = env
    ids = set(_notebooks(client, 7))
    seen, offset = [], 0
    while True:
        r = client.get("/api/notebooks", params={"limit": 3, "offset": offset})
        seen += [row["id"] for row in r.json()]
        if "x-next-offset" not in r.headers:
            break
        offset = int(r.headers["x-next-offset"])
    assert len(seen) == len(set(seen)) == 7 and set(seen) == ids


def test_the_default_limit_is_fifty_and_the_maximum_is_two_hundred(env):
    client, _ = env
    _notebooks(client, 3)
    assert len(client.get("/api/notebooks").json()) == 3
    assert len(client.get("/api/notebooks", params={"limit": 100000}).json()) == 3
    assert client.get("/api/notebooks", params={"limit": 0}).status_code == 200


def test_a_negative_offset_is_not_an_error_and_starts_at_the_top(env):
    client, _ = env
    _notebooks(client, 2)
    assert len(client.get("/api/notebooks", params={"offset": -5}).json()) == 2


def test_datasets_are_paged(env):
    client, _ = env
    for i in range(3):
        r = client.post("/api/datasets", content=f"a,b\n{i},2\n".encode(),
                        headers={"content-type": "application/octet-stream", "x-file-name": f"d{i}.csv"})
        assert r.status_code == 201
    page = client.get("/api/datasets", params={"limit": 2})
    assert isinstance(page.json(), list) and len(page.json()) == 2
    assert page.headers["x-next-offset"] == "2"
    tail = client.get("/api/datasets", params={"limit": 2, "offset": 2})
    assert len(tail.json()) == 1 and "x-next-offset" not in tail.headers


def test_notebook_turns_are_paged_in_order(env):
    client, service = env
    nid = _notebooks(client, 1)[0]
    for i in range(5):
        mid = service.store.create_mission(f"question {i}", {"mode": "quick"}, notebook_id=nid)
        service.store.set_status(mid, "completed")        # a finished turn, so the next one is not refused as busy
    first = client.get(f"/api/notebooks/{nid}/turns", params={"limit": 2})
    assert isinstance(first.json(), list) and len(first.json()) == 2
    assert first.headers["x-next-offset"] == "2"
    rest = client.get(f"/api/notebooks/{nid}/turns", params={"limit": 2, "offset": 2})
    assert len(rest.json()) == 2 and rest.headers["x-next-offset"] == "4"
    last = client.get(f"/api/notebooks/{nid}/turns", params={"limit": 2, "offset": 4})
    assert len(last.json()) == 1 and "x-next-offset" not in last.headers
    all_ids = [t["id"] for t in first.json() + rest.json() + last.json()]
    assert len(set(all_ids)) == 5


def _quick_missions(service, n):
    """Quick forecasts written straight to the table (a planner is not needed to list them)."""
    now = time.time()
    with service.store.lock:
        for i in range(n):
            service.store.conn.execute(
                "INSERT INTO missions (id, goal, status, budget_json, created, updated) VALUES (?,?,?,?,?,?)",
                (f"m{i:04d}", f"quick {i}", "completed", "{}", now + i, now + i))
    return [f"m{i:04d}" for i in range(n)]


def test_missions_list_says_when_another_page_exists(env):
    """Audit F-02: the sidebar read only the first 200 quick forecasts and never knew the rest existed."""
    client, service = env
    _quick_missions(service, 5)
    first = client.get("/api/missions", params={"limit": 2})
    assert first.status_code == 200 and isinstance(first.json(), list) and len(first.json()) == 2
    assert first.headers["x-next-offset"] == "2"
    last = client.get("/api/missions", params={"limit": 2, "offset": 4})
    assert len(last.json()) == 1 and "x-next-offset" not in last.headers


def test_missions_pages_cover_every_mission_once(env):
    client, service = env
    ids = set(_quick_missions(service, 7))
    seen, offset = [], 0
    while True:
        r = client.get("/api/missions", params={"limit": 3, "offset": offset})
        seen += [row["id"] for row in r.json()]
        if "x-next-offset" not in r.headers:
            break
        offset = int(r.headers["x-next-offset"])
    assert len(seen) == len(set(seen)) == 7 and set(seen) == ids


def test_a_mission_list_of_exactly_one_page_has_no_next_offset(env):
    client, service = env
    _quick_missions(service, 2)
    r = client.get("/api/missions", params={"limit": 2})
    assert len(r.json()) == 2 and "x-next-offset" not in r.headers
