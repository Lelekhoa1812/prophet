"""A short dated history still delivers a forecast, and the console chart is told why it could not be backtested."""
from __future__ import annotations

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.sandbox.runner import SANDBOX_ROOT
from prophet_agent.tools import default_tools

RID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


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


def test_a_short_history_artifact_carries_the_history_note(tmp_path, monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _StubEngine()))
    monkeypatch.setattr("prophet_agent.runtime.goal.contracts.check_evidence", lambda *a, **k: [])
    run = SANDBOX_ROOT / RID / "out"
    run.mkdir(parents=True, exist_ok=True)
    dates = [f"{2024 + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}-01" for m in range(1, 26)]
    values = list(np.linspace(2000, 3600, len(dates)))
    (run / "series.json").write_text(json.dumps({"series": values, "dates": dates}), encoding="utf-8")
    try:
        _run_short_history_mission(tmp_path)
    finally:
        import shutil
        shutil.rmtree(SANDBOX_ROOT / RID, ignore_errors=True)


def _run_short_history_mission(tmp_path):
    brain = ScriptedBrain(
        plans=[{"action": "call_tool", "tool": "forecast_report", "rationale": "pack",
                "args": {"source": {"run_id": RID, "file": "out/series.json"}, "horizon": 12,
                         "title": "Gold", "goal": "forecast gold month by month over the next year"}},
               {"action": "finish", "rationale": "x"}, {"action": "finish", "rationale": "x"},
               {"action": "finish", "rationale": "x"}],
        evals=[{"verdict": "met", "reason": "files built", "answer": "pack ready"}])
    service = MissionService(tmp_path / "api.sqlite", lambda: brain, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    mid = client.post("/api/missions", json={"goal": "forecast gold month by month over the next year"}).json()["id"]
    service.wait(mid, timeout=60)
    arts = client.get(f"/api/missions/{mid}/artifacts").json()
    assert arts and arts[0]["forecast"]
    note = str(arts[0]["forecast"].get("history_note") or "")
    assert "backtested" in note and "25" in note
