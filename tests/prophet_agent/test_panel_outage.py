"""The panel waits through an API restart instead of recording the mission as an error (round 20261204-132101, AURATE: the API was
restarted while the mission ran, the poll got 'Connection refused', and the record ended with no final status)."""
from __future__ import annotations

import urllib.error

import pytest

from tests.prophet_agent.test_panel_unattended_pick import _panel


def test_a_refused_connection_is_waited_out_and_counted(monkeypatch):
    panel = _panel()
    replies = [urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")), ConnectionResetError("reset"),
               {"status": "running"}]

    def fake_call(method, path, *a, **k):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(panel, "call", fake_call)
    monkeypatch.setattr(panel.time, "sleep", lambda s: None)
    record: dict = {}
    assert panel._poll("t1", record) == {"status": "running"}
    assert record["api_outages"] == 2 and "ConnectionResetError" in record["last_outage"]


def test_an_outage_longer_than_the_limit_still_raises(monkeypatch):
    panel = _panel()

    def refuse(*a, **k):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(panel, "call", refuse)
    monkeypatch.setattr(panel.time, "sleep", lambda s: None)
    monkeypatch.setattr(panel, "OUTAGE_SECONDS", -1)
    with pytest.raises(urllib.error.URLError):
        panel._poll("t1", {})
