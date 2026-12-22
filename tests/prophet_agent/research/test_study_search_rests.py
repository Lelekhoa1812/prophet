"""A study index that names how long to stay away is left alone that long, and health studies have an index of their own."""
import io
import json
from urllib.error import HTTPError

import pytest

from prophet_agent.research import search as s


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path))
    monkeypatch.setattr(s, "PACE_S", 0.0)
    s.reset_backend_health()
    yield
    s.reset_backend_health()


def _spent(wait):
    return HTTPError("https://api.openalex.org/works", 429, "Too Many Requests", {"Retry-After": wait}, io.BytesIO(b""))


@pytest.mark.parametrize("wait,least,most", [("66673", 66000, 66673), ("999999999", 86000, 86400), ("5", 0, 0), ("soon", 0, 0), (None, 0, 0)])
def test_a_named_wait_is_kept(wait, least, most):
    s._record("openalex", "failed", transient=True, rest_s=s._asked_to_wait(_spent(wait)))
    assert least <= s._cooling_left("openalex") <= most


def test_a_spent_index_is_asked_once_and_the_others_answer(monkeypatch):
    asked = []

    def get(url):
        asked.append(url.split("/")[2])
        if "openalex" in url:
            raise _spent("66673")
        if "crossref" in url:
            return b'{"message": {"items": []}}'
        return json.dumps({"resultList": {"result": [{"title": "Dengue in the Mekong Delta", "doi": "10.1/x", "id": "1", "source": "MED",
                           "firstPublicationDate": "2026-11-23", "abstractText": "<h4>Aim</h4>Forecast",
                           "journalInfo": {"journal": {"title": "Wellcome Open Research"}}}]}}).encode()

    monkeypatch.setattr(s, "_http_get", get)
    first = s.web_search("dengue forecast Vietnam", kind="studies", backoff_s=0, use_cache=False)
    s.web_search("dengue climate Vietnam", kind="studies", backoff_s=0, use_cache=False)
    assert asked.count("api.openalex.org") == 1
    hit = first[0]
    assert (hit.url, hit.date, hit.source, hit.backend) == ("https://doi.org/10.1/x", "2026-11-23", "Wellcome Open Research", "europepmc")
    assert hit.snippet == "Aim Forecast"


def test_the_request_accepts_the_json_the_study_indexes_send():
    """Crossref and Europe PMC answered 406 Not Acceptable to a request that took only feeds (2026-12-23)."""
    assert "application/json" in s.HTTP_HEADERS["Accept"] and "application/rss+xml" in s.HTTP_HEADERS["Accept"]


def test_the_indexes_take_turns(monkeypatch):
    def rows(query, backend, **kw):
        return [{"title": f"{backend} {i}", "href": f"https://{backend}.org/{i}", "body": ""} for i in range(5)]

    monkeypatch.setattr(s, "_study_rows", rows)
    hits = s.web_search("four day week productivity", kind="studies", max_results=6, backoff_s=0, use_cache=False)
    assert [h.title for h in hits] == ["openalex 0", "europepmc 0", "crossref 0", "openalex 1", "europepmc 1", "crossref 1"]
