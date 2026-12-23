"""The impact map route and the period names of a stored forecast."""
import json
import time

from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.tools import default_tools
from prophet_agent.tools.report_tool import step_labels


def test_each_step_is_named_by_its_quarter_or_its_date_and_never_guessed():
    q = {"point": [1, 2], "future_dates": ["2026-12-31", "2027-03-31"], "last_observed": {"date": "2026-09-30", "value": 1}}
    assert [x[:21] for x in step_labels(q)] == ["December quarter 2026", "March quarter 2027 (J"[:21]]
    assert step_labels({"point": [1, 2, 3], "future_dates": ["2026-12-05", "2026-12-06", "2026-12-07"]}) == [
        "2026-12-05", "2026-12-06", "2026-12-07"]
    assert step_labels({"point": [1, 2], "future_dates": ["2026-12-31", "2027-01-31"]}) == ["Dec 2026", "Jan 2027"]
    assert step_labels({"point": [1]}) is None
    assert step_labels({"point": [1, 2], "future_dates": ["2026-12-05"]}) is None


def _mission(service, mid, answer):
    now = time.time()
    with service.store.lock:
        service.store.conn.execute("INSERT INTO missions (id, goal, status, budget_json, created, updated, answer_json) "
                                   "VALUES (?,?,?,?,?,?,?)", (mid, "Why did rents rise?", "completed", "{}", now, now, answer))


def test_the_route_reads_the_recorded_factors_and_an_empty_map_is_not_an_error(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    client = TestClient(create_app(service), base_url="http://127.0.0.1:8000")
    finding = {"family": "policy", "kind": "researched", "effect": "rents rise more slowly", "signal": "Cash rate held", "direction": "down",
               "mechanism": "Higher repayments cut borrowing", "route": ["Cash rate", "Borrowing", "Rents"],
               "size": {"none": "no study measures it"}, "confidence": "low", "evidence": "https://example.org/a"}
    call = {"kind": "tool", "tool": "driver_map", "args": {"action": "record", "findings": [finding]},
            "result": {"ok": True, "recorded": 1}}
    _mission(service, "a" * 32, json.dumps({"answer": "x", "evidence": [call]}))
    _mission(service, "b" * 32, None)
    try:
        full = client.get(f"/api/missions/{'a' * 32}/impact-map").json()
        assert full["empty"] is False and "Cash rate" in json.dumps(full)
        assert client.get(f"/api/missions/{'b' * 32}/impact-map").json()["empty"] is True
        assert client.get(f"/api/missions/{'c' * 32}/impact-map").status_code == 404
    finally:
        service.close()
