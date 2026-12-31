"""The backtest's window table reaches the reader: the artifacts listing shows the file (owner, 31 December 2026)."""
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.sandbox.runner import SANDBOX_ROOT

RID = "b7c2d9e4f1a84c3b9d6e5f4a3b2c1d09"


@pytest.fixture
def listed(tmp_path):
    out = SANDBOX_ROOT / RID / "out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "backtest_windows.csv").write_text("window,actual\n1,2\n", encoding="utf-8")
    service = MissionService(tmp_path / "db.sqlite", lambda *a, **k: None, {})
    mid = service.store.create_mission("backtest the series", {})

    def run(result):
        with service.store.lock:
            service.store.conn.execute(
                "INSERT INTO tool_calls (idem_key, mission_id, step_idx, tool, args_json, status, result_json, updated) "
                "VALUES (?,?,?,?,?,?,?,?)", (f"k{result}", mid, 1, "backtest_series", "{}", "done", json.dumps(result), 0.0))
        return TestClient(create_app(service)).get(f"/api/missions/{mid}/artifacts").json()

    yield run
    shutil.rmtree(SANDBOX_ROOT / RID, ignore_errors=True)


def test_the_window_table_of_a_backtest_is_listed(listed):
    items = listed({"run_id": RID, "windows_file": "out/backtest_windows.csv", "verdict": "no_clear_difference"})
    assert [i["run_id"] for i in items] == [RID]
    assert [f["path"] for f in items[0]["files"]] == ["out/backtest_windows.csv"] and items[0]["forecast"] is None


def test_a_backtest_with_no_table_adds_nothing(listed):
    assert listed({"verdict": "no_clear_difference"}) == []
