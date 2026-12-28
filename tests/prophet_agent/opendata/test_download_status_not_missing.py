"""A refused download names the HTTP status. It does not claim the series is missing.

Live SPX 28a89331 (2026-12-28): FRED answered HTTP 403 for SP500, and the tool then said FRED has no series SP500.
"""
import pytest

from prophet_agent.datasets import DatasetStore
from prophet_agent.opendata.fetch import DownloadError
from prophet_agent.tools import opendata_tools as od


def test_a_fred_403_does_not_claim_the_series_is_missing(tmp_path, monkeypatch):
    def refused(*_a, **_k):
        raise DownloadError("HTTP 403; only a 200 response is used")

    monkeypatch.setattr(od, "download_to_dataset", refused)
    tool = od.download_open_data_tool(od.OpenDataContext(DatasetStore(tmp_path), None), od.LiveMounts(None))
    with pytest.raises(ValueError, match="HTTP 403") as err:
        tool.fn({"source": "fred", "params": {"id": "SP500"}}, "k-403")
    assert "has no series" not in str(err.value)
    assert "HTTP 403" in str(err.value)


def test_a_fred_404_still_names_the_missing_series(tmp_path, monkeypatch):
    def missing(*_a, **_k):
        raise DownloadError("HTTP 404; only a 200 response is used")

    monkeypatch.setattr(od, "download_to_dataset", missing)
    tool = od.download_open_data_tool(od.OpenDataContext(DatasetStore(tmp_path), None), od.LiveMounts(None))
    with pytest.raises(ValueError, match="HTTP 404") as err:
        tool.fn({"source": "fred", "params": {"id": "NOTASERIES"}}, "k-404")
    assert "has no series" in str(err.value)
    assert "find the code" not in str(err.value)


def test_a_repeated_web_download_failure_does_not_order_another_source(tmp_path, monkeypatch):
    from prophet_agent.opendata import fetch
    from prophet_agent.research import netguard

    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: ["93.184.216.34"])

    def refused(*_a, **_k):
        raise DownloadError("HTTP 403; only a 200 response is used")

    monkeypatch.setattr(fetch, "download", refused)
    live = od.LiveMounts(None)
    tool = od.download_web_data_tool(od.OpenDataContext(DatasetStore(tmp_path), None), live)
    with pytest.raises(DownloadError, match="HTTP 403"):
        tool.fn({"url": "https://data.example.org/files/daily.csv"}, "k1")
    with pytest.raises(ValueError, match="already failed in this mission") as err:
        tool.fn({"url": "https://data.example.org/files/daily.csv"}, "k2")
    assert "another source" not in str(err.value)
    assert "do not" in str(err.value).lower() or "not fetched" in str(err.value)
