"""Panel round 20261212-131838 (AURATE): data.api.abs.gov.au answers the ABS labour force table, a registry primary page for
the labour family, as application/vnd.sdmx.data+csv. web_fetch refused it as "not text" and remembered the refusal for a day,
so every labour search lost it. A +csv or +json structured-syntax suffix (RFC 6839) is read as CSV or JSON, and a remembered
"not text" failure for a type now read is tried again."""
import httpx
import pytest

from prophet_agent.research import fetch
from prophet_agent.research.fetch import _failure_path, fetch_page
from prophet_agent.research.netguard import HostThrottle, Robots
from prophet_agent.research.search import write_cache

PUBLIC = "93.184.216.34"
ABS = "https://data.api.abs.gov.au/rest/data/ABS,LF,1.0.0/M13.3.1599.20.AUS.M?format=csv"
SDMX = b"DATAFLOW,MEASURE,TIME_PERIOD,OBS_VALUE\nABS:LF(1.0.0),M13,2026-10,4.3\nABS:LF(1.0.0),M13,2026-11,4.4\n"


def _fetch(tmp_path, monkeypatch, url, body, content_type, use_cache=False, calls=None):
    monkeypatch.setenv("PROPHET_RESEARCH_CACHE", str(tmp_path / "cache"))

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if calls is not None:
            calls.append(str(request.url))
        return httpx.Response(200, headers={"content-type": content_type}, content=body)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    resolver = lambda host, port: [PUBLIC]
    return fetch_page(url, client=client, resolver=resolver, robots=Robots(client=client, resolver=resolver),
                      throttle=HostThrottle(0.0), use_cache=use_cache, cache_dir=tmp_path / "cache")


@pytest.mark.parametrize("content_type", ["application/vnd.sdmx.data+csv", "application/vnd.sdmx.data+csv; version=2.0.0"])
def test_an_sdmx_csv_response_is_read_as_csv(tmp_path, monkeypatch, content_type):
    page = _fetch(tmp_path, monkeypatch, ABS, SDMX, content_type)
    assert page.ok is True, page.note
    assert "2026-11,4.4" in page.text


def test_a_json_suffix_is_read_as_json(tmp_path, monkeypatch):
    page = _fetch(tmp_path, monkeypatch, "https://api.example.org/data", b'{"value": 4.4}', "application/vnd.sdmx.data+json")
    assert page.ok is True, page.note
    assert "4.4" in page.text


def test_a_markdown_page_is_read_as_written(tmp_path, monkeypatch):
    page = _fetch(tmp_path, monkeypatch, "https://flows.example.org/md/2026-12", b"# Flows\n\n| day | net |\n|---|---|\n| 2026-12-21 | 214.5 |\n" * 4,
                  "text/markdown; charset=utf-8")
    assert page.ok is True, page.note
    assert "| 2026-12-21 | 214.5 |" in page.text


def test_other_media_types_are_still_not_text(tmp_path, monkeypatch):
    page = _fetch(tmp_path, monkeypatch, "https://api.example.org/data", b"\x89PNG....", "image/png")
    assert page.ok is False and page.note.startswith("content type image/png is not text")


def test_a_remembered_refusal_of_a_type_now_read_is_tried_again(tmp_path, monkeypatch):
    old = ("content type application/vnd.sdmx.data+csv is not text; only HTML, plain text, CSV and JSON are read")
    write_cache(_failure_path(ABS, tmp_path / "cache"), {"note": old, "kind": "media", "status": 200})
    calls: list[str] = []
    page = _fetch(tmp_path, monkeypatch, ABS, SDMX, "application/vnd.sdmx.data+csv", use_cache=True, calls=calls)
    assert page.ok is True, page.note
    assert len(calls) == 1          # fetched again, not answered from the remembered refusal


def test_a_remembered_octet_stream_csv_refusal_is_tried_again(tmp_path, monkeypatch):
    url = "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"
    old = "content type application/octet-stream is not text; only HTML, plain text, CSV and JSON are read"
    write_cache(_failure_path(url, tmp_path / "cache"), {"note": old, "kind": "media", "status": 200})
    page = _fetch(tmp_path, monkeypatch, url, b"Title,3 year\n30-Nov-2026,4.12\n", "application/octet-stream", use_cache=True)
    assert page.ok is True, page.note


def test_a_remembered_refusal_of_an_unread_type_still_holds(tmp_path, monkeypatch):
    url = "https://api.example.org/chart"
    write_cache(_failure_path(url, tmp_path / "cache"),
                {"note": "content type image/png is not text; only HTML, plain text, CSV and JSON are read",
                 "kind": "media", "status": 200})
    calls: list[str] = []
    page = _fetch(tmp_path, monkeypatch, url, b"\x89PNG", "image/png", use_cache=True, calls=calls)
    assert page.ok is False and "remembered" in page.note and calls == []
    assert fetch.failure_kind(page.note) == "media"
