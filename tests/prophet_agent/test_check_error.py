"""A check that raises is reported, not passed (architecture review of 2026-12-12, story S-delivered-3).

prediction_checks turned any exception in its 37 checks into "no finding", so a broken check passed every answer and nothing
recorded it. A crash is now a warn-level check_error naming the check, written once as a check.error event by the loop and
kept by the corpus check, so the gate shows a check that starts or stops raising.
"""
from __future__ import annotations

from types import SimpleNamespace

from prophet_agent import corpus_check
from prophet_agent.runtime import goal, prediction_quality


def _boom(*_a, **_k):
    raise ValueError("bad row")


def test_a_check_that_raises_is_a_named_warn_finding(monkeypatch):
    monkeypatch.setattr(prediction_quality, "check_flat_centre", _boom)
    found = [c for c in prediction_quality.prediction_checks([], "", "") if c["name"] == "check_error"]
    assert len(found) == 1
    assert found[0]["check"] == "check_flat_centre" and found[0]["severity"] == "warn" and not found[0]["ok"]
    assert "ValueError: bad row" in found[0]["detail"]


def test_a_check_error_does_not_block():
    from prophet_agent.runtime import contracts
    err = prediction_quality.check_error(lambda: _boom(), ValueError("x"))
    assert contracts.blocking([err]) == []


class _Store:
    def __init__(self):
        self.events = []

    def append_event_once(self, mission_id, kind, payload, key):
        if any(k == kind and p.get(key) == payload.get(key) for k, p in self.events):
            return None
        self.events.append((kind, payload))
        return len(self.events)


def test_the_loop_writes_each_check_error_once():
    ctx = SimpleNamespace(store=_Store(), mission_id="m1")
    err = {"name": "check_error", "check": "check_flat_centre", "detail": "check_flat_centre raised ValueError: x"}
    goal._record_check_errors(ctx, [err, {"name": "x", "ok": True}])
    goal._record_check_errors(ctx, [err])
    assert ctx.store.events == [("check.error", {"check": "check_flat_centre", "detail": err["detail"]})]


def test_the_corpus_check_reports_a_check_that_starts_raising():
    lines = corpus_check.compare({"r/GOLD": {"blocking": []}}, {"r/GOLD": {"blocking": [], "check_errors": ["check_grain"]}})
    assert lines == ["r/GOLD: check_grain now raises"]
