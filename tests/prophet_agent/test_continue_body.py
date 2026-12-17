"""The continue route reads an optional {"model": id} body. A body whose model is not a string is a client error (422), not
a crash: the model gate compares the id with the catalogue, which expects a string."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools


class _Brain:
    def decide(self, messages, schema, name):
        return {"action": "finish", "rationale": "done"}


@pytest.fixture()
def client(tmp_path):
    service = MissionService(tmp_path / "continue.sqlite", lambda model=None: _Brain(), default_tools())
    yield TestClient(create_app(service), base_url="http://127.0.0.1:8000", raise_server_exceptions=False), service
    service.close()


@pytest.mark.parametrize("body", [{"model": 5}, {"model": ["x"]}, {"model": {"id": "x"}}, {"model": True}])
def test_a_non_string_model_is_refused_with_422_not_a_crash(client, body):
    api, service = client
    mid = service.create("a checkpointed question")
    service.store.set_status(mid, "checkpoint")
    r = api.post(f"/api/missions/{mid}/continue", json=body)
    assert r.status_code == 422, r.text
    assert service.store.mission(mid)["status"] == "checkpoint"      # nothing changed


def test_an_empty_or_absent_model_still_means_the_default_chain(client):
    api, service = client
    mid = service.create("a checkpointed question")
    service.store.set_status(mid, "checkpoint")
    r = api.post(f"/api/missions/{mid}/continue", json={"model": ""})
    assert r.status_code != 422, r.text     # empty means "no model chosen", as before
