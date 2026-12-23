"""Shared fixtures for the agent tests."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def no_background_title_provider_calls(monkeypatch):
    """A scripted API test must not spend real provider calls on a background sidebar title.

    Individual title tests can explicitly supply their fake namer. Live workflow probes
    run outside pytest and retain the production title path.
    """
    from prophet_agent.api import titles
    monkeypatch.setattr(titles, "name_in_background", lambda *args, **kwargs: None)


@pytest.fixture()
def old_stop_gate(monkeypatch):
    """The stop limits from before the progress-aware gate (2026-11-27): no pivots, three rejected finishes. Tests written to
    check when stall and rejection detection fire use it, so they keep checking the detection; the pivot and the later
    write-up are tested in test_stop_gate_progress.py."""
    from prophet_agent.runtime import goal

    monkeypatch.setattr(goal, "MAX_PIVOTS", 0)
    monkeypatch.setattr(goal, "PIVOT_AFTER_REJECTIONS", 99)
    monkeypatch.setattr(goal, "MAX_REJECTED_FINISHES", 3)


@pytest.fixture(autouse=True)
def no_native_search_network(monkeypatch):
    """The native search backends (search.NATIVE_BACKENDS) fetch over HTTP. No test reaches the network: they fail as a
    backend would, unless a test replaces search._native_rows or search._http_get itself."""
    from prophet_agent.research import search

    def offline(url):
        raise ConnectionError("tests run offline")

    monkeypatch.setattr(search, "_http_get", offline)
    monkeypatch.setenv("OPENALEX_API_KEY", "")      # the owner's key in .env is not read by a test unless it sets one


@pytest.fixture(autouse=True)
def no_freerouter_research(monkeypatch):
    """FreeRouter's search, reader and rerank (research/freerouter.py) read the real key from .env. No test reaches them: the
    tools are switched off unless a test switches them on with a fake transport."""
    monkeypatch.setenv("PROPHET_FREEROUTER_TOOLS", "0")
    monkeypatch.setenv("PROPHET_KEYED_SEARCH", "0")     # the owner's search keys (research/keyed.py), same reason


@pytest.fixture(autouse=True)
def no_jev(monkeypatch):
    """Jev (jev/client.py) reads the real key from .env. No test reaches it: the client is switched off unless a test switches it
    on with a fake transport."""
    monkeypatch.setenv("PROPHET_JEV_TOOLS", "0")
