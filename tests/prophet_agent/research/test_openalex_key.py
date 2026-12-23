"""The owner's OpenAlex key raises the daily allowance. It travels in a header, so it is never part of an address."""
from __future__ import annotations

from prophet_agent.research import search as s


def _capture(monkeypatch):
    seen = []

    def get(url, headers=None):
        seen.append((url, headers))
        return b'{"results": []}'

    monkeypatch.setattr(s, "_http_get", get)
    return seen


def test_the_key_is_sent_in_a_header_and_not_in_the_address(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "oa-test-value")
    seen = _capture(monkeypatch)
    s._study_rows("housing supply", "openalex", timelimit=None, max_results=3)
    url, headers = seen[0]
    assert headers == {"Authorization": "Bearer oa-test-value"}
    assert "oa-test-value" not in url


def test_without_a_key_nothing_is_added(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "")
    seen = _capture(monkeypatch)
    s._study_rows("housing supply", "openalex", timelimit=None, max_results=3)
    assert seen[0][1] is None


def test_the_other_indexes_never_receive_it(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "oa-test-value")
    seen = _capture(monkeypatch)
    for backend in ("europepmc", "crossref"):
        s._study_rows("housing supply", backend, timelimit=None, max_results=3)
    assert [h for _, h in seen] == [None, None]
