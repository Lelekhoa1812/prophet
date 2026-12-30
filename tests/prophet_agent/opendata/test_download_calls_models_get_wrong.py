"""Download calls a model phrases slightly wrong are served or told the right route.

Run of 30 December 2026: an unemployment mission spent 33 of 182 failed or refused calls on these three shapes."""
import time

import httpx
import pytest

from prophet_agent.opendata import fetch, sources
from prophet_agent.runtime.runner import ArgumentRejected
from prophet_agent.tools import opendata_tools as od


def test_format_csv_is_dropped_where_the_request_already_asks_for_csv():
    key, params, notes = sources.resolve("abs_sdmx", {"flow": "ABS,LF,1.0.0", "key": "M13.3.1599.20.AUS.M",
                                                      "format": "csv"})
    assert "format" not in params and any("format" in note for note in notes)
    sources.build_url(key, params)


def test_another_format_is_still_refused():
    key, params, _ = sources.resolve("abs_sdmx", {"flow": "ABS,LF,1.0.0", "key": "M13.3.1599.20.AUS.M",
                                                  "format": "json"})
    with pytest.raises(ValueError, match="unknown parameter 'format'"):
        sources.build_url(key, params)


def test_a_web_address_without_a_source_names_the_tool_that_takes_one():
    tool = od.download_open_data_tool(od.OpenDataContext.__new__(od.OpenDataContext), od.LiveMounts.__new__(od.LiveMounts))
    with pytest.raises(ArgumentRejected, match="download_web_data"):
        tool.fn({"url": "https://data.api.abs.gov.au/rest/data/ABS,LF,1.0.0/M13", "format": "csv"}, "k")


def _read(body: bytes, media: str) -> dict:
    response = httpx.Response(200, content=body, headers={"content-type": media})
    return fetch._read("https://example.org/x", response, max_bytes=10_000, deadline=time.monotonic() + 5)


def test_a_structured_json_suffix_is_read_as_json():
    got = _read(b'{"data": {"dataSets": []}}', "application/vnd.sdmx.data+json; charset=utf-8")
    assert got["content_type"] == "application/json"


def test_a_structured_json_suffix_with_another_body_is_refused():
    with pytest.raises(fetch.DownloadError, match="parses as JSON"):
        _read(b"<html>not json</html>", "application/vnd.sdmx.data+json")
