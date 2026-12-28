"""A delivered forecast chart names where the series came from.

Values typed into the call with no provenance block are "source not recorded". The chart must not call them "Your data"
as if the person supplied a labelled series.
"""
from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools import default_tools


class ScriptedBrain:
    def __init__(self, plans, evals):
        self.plans, self.evals = list(plans), list(evals)

    def decide(self, messages, schema, name):
        if name == "research_plan":
            return {}
        return (self.plans if name == "plan" else self.evals).pop(0)


class _StubEngine:
    checkpoint = "stub"
    global_context = 64

    def forecast_batch(self, series_list, horizon):
        n = len(series_list)
        point = np.stack([np.full(horizon, float(np.asarray(x)[-1])) for x in series_list])
        q = np.tile(np.linspace(0, 8, 9), (n, horizon, 1))
        return Forecast(point, q)


@pytest.fixture(autouse=True)
def no_real_keys(monkeypatch):
    import prophet_agent.nim.transport as transport
    monkeypatch.setattr(transport, "load_keys", lambda *a, **k: [])


def test_a_forecast_artifact_names_an_unrecorded_source(tmp_path, monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _StubEngine()))
    monkeypatch.setattr("prophet_agent.runtime.goal.contracts.check_evidence", lambda *a, **k: [])
    values = [float(10 + (i % 5)) for i in range(40)]
    brain = ScriptedBrain(
        plans=[{"action": "call_tool", "tool": "forecast_report", "rationale": "pack",
                "args": {"values": values, "horizon": 4, "title": "Demand"}},
               {"action": "finish", "rationale": "x"}, {"action": "finish", "rationale": "x"},
               {"action": "finish", "rationale": "x"}],
        evals=[{"verdict": "met", "reason": "files built", "answer": "pack ready"}])
    service = MissionService(tmp_path / "api.sqlite", lambda: brain, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    mid = client.post("/api/missions", json={"goal": "make a forecast pack"}).json()["id"]
    service.wait(mid, timeout=60)
    arts = client.get(f"/api/missions/{mid}/artifacts").json()
    assert arts and arts[0]["forecast"]
    assert arts[0]["forecast"].get("provenance_label") == "source not recorded"
