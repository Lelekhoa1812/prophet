"""Data in any JSON shape can be used, and a search can name any publisher (missions BTC and HOUSING, 2026-12-22)."""
import json

import pytest

from prophet_agent.datasets import DatasetStore
from prophet_agent.opendata import catalogue, fetch
from prophet_agent.opendata.store import nested_json
from prophet_agent.tools import opendata_tools as ot

DAYS = [{"date": f"2026-12-{d:02d}", "flow": d * 1.5, "by_fund": {"A": d}} for d in range(1, 21)]
FILE = {"name": "Daily flows", "provider": {"name": "x"}, "days": DAYS, "months": [{"m": "2026-12", "flow": 1}]}


@pytest.fixture
def download(monkeypatch, tmp_path):
    calls = []

    def fake(url, **_):
        calls.append(url)
        return {"bytes": json.dumps(FILE).encode(), "content_type": "application/json", "final_url": url,
                "retrieved_at": "2026-12-22T00:00:00Z"}
    monkeypatch.setattr(fetch, "download", fake)
    store = DatasetStore(tmp_path / "datasets")
    tool = ot.download_web_data_tool(ot.OpenDataContext(store=store, attach=None), ot.LiveMounts({}))
    return lambda: tool.fn({"url": "https://flows.test/data.json"}, "k"), calls


def test_nested_json_is_stored_with_the_place_of_its_records(download):
    run, calls = download
    for _ in range(2):                                  # the second call answers from the stored copy, with the same description
        out = run()
        assert out["row_count"] == 20 and out["columns"] == ["date", "flow", "by_fund"]
        assert out["records_at"] == "json.load(open(path))['days']" and out["sandbox_file"].endswith(".json")
        assert any(line.startswith("['months']") for line in out["outline"])
    assert len(calls) == 1


def test_the_place_given_is_code_that_reads_the_records(tmp_path):
    deep = {"a": [{"b": 1}, {"b": 2}], "r": {"it's": [[1, 2], {"rows": DAYS}]}}
    path = tmp_path / "x.json"
    path.write_text(json.dumps(deep))
    shape = nested_json(path.read_bytes())
    assert eval(shape["records_at"], {"json": json, "path": path, "open": open}) == DAYS


@pytest.mark.parametrize("body", [{"error": {"code": 404, "message": "no such series"}}, {}, [], "text", 4])
def test_an_error_message_is_not_stored_as_data(body):
    with pytest.raises(ValueError):
        ot._json_preview(json.dumps(body).encode())


def _catalogue(monkeypatch, hits, listed):
    def get(url):
        if "/search?" in url:
            return {"results": {"docs": [{"provider_code": p, "code": c, "name": n} for p, c, n in hits]}}
        if listed is None:
            raise fetch.DownloadError("HTTP 404")
        return {"datasets": {"docs": [{"code": c, "name": n} for c, n in listed]}}
    monkeypatch.setattr(catalogue, "_get", get)


def test_naming_a_publisher_searches_its_datasets(monkeypatch):
    _catalogue(monkeypatch, [("SCB", "R1", "Lending"), ("RBA", "F6", "Housing lending rates")], [])
    assert [d["dataset"] for d in catalogue.search("lending rates", provider="rba")["datasets"]] == ["F6"]


def test_a_publisher_with_no_match_lists_what_it_publishes_nearest_first(monkeypatch):
    _catalogue(monkeypatch, [], [("A1", "Balance sheet"), ("F5", "Indicator lending rates")])
    found = catalogue.search("F5 lending rates 1 year fixed owner occupier", provider="RBA")["datasets"]
    assert [d["dataset"] for d in found] == ["F5", "A1"] and found[0]["next"]["args"]["dataset"] == "RBA/F5"


def test_an_unknown_publisher_code_is_said_and_everything_is_searched(monkeypatch):
    _catalogue(monkeypatch, [("ILO", "UNE", "Unemployment rate")], None)
    out = catalogue.search("unemployment rate", provider="NOPE")
    assert out["datasets"] and out["note"].startswith("NOPE is not a provider code")
