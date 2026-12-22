"""The ABS's own catalogue (2026-12-22): a Sydney house-price mission searched the mirror fourteen times and fell back to a
national index that stopped in 2021, while the ABS publishes the Sydney median every quarter."""
import json

import pytest

from prophet_agent.opendata import abs_catalogue, catalogue, sources

FLOWS = {"data": {"dataflows": [
    {"id": "RPPI", "version": "1.0.0", "name": "Residential Property Price Index",
     "description": "CEASED - Dataset: RPPI. Estimates of changes in residential property prices."},
    {"id": "RES_DWELL", "version": "1.0.0", "name": "Residential Dwellings: Unstratified Medians by Dwelling Type",
     "description": "Dataset: RES_DWELL. Total value, number and mean price of Australia's dwellings."},
    {"id": "LF", "version": "1.0.0", "name": "Labour Force", "description": "Employment and unemployment."},
]}}
SERIES = ("STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,MEASURE,Measure,REGION,Region,FREQ,Frequency,TIME_PERIOD,Time Period,"
          "OBS_VALUE,Observation Value,UNIT_MEASURE,Unit of Measure\n"
          "DATAFLOW,x,x,I,3,Median Price of Established House Transfers,2GMEL,Greater Melbourne,Q,Quarterly,2026-Q3,,905,,AUD,Australian Dollars\n"
          "DATAFLOW,x,x,I,3,Median Price of Established House Transfers,1GSYD,Greater Sydney,Q,Quarterly,2026-Q3,,1400,,AUD,Australian Dollars\n"
          "DATAFLOW,x,x,I,9,Median Price in Sydney (old basis),1GSYD,Greater Sydney,Q,Quarterly,2014-Q1,,700,,AUD,Australian Dollars\n")


@pytest.fixture
def asked(monkeypatch, tmp_path):
    seen = []

    def download(url, **_kw):
        seen.append(url)
        return {"bytes": (json.dumps(FLOWS) if "/dataflow/" in url else SERIES).encode()}
    monkeypatch.setattr(abs_catalogue.fetch, "download", download)
    monkeypatch.setattr(abs_catalogue, "_cache_file", lambda: tmp_path / "abs.json")
    monkeypatch.setattr(abs_catalogue, "_FLOWS", None)
    monkeypatch.setattr(abs_catalogue, "_SERIES", {})
    return seen


def test_the_publishers_own_catalogue_lists_live_datasets_before_ceased_ones(asked):
    got = catalogue.search("Sydney residential property prices", provider="ABS")
    assert [d["dataset"] for d in got["datasets"]] == ["RES_DWELL", "RPPI"]
    assert got["datasets"][1]["ceased"] is True and "ceased" not in got["datasets"][0]
    assert got["datasets"][0]["next"]["args"]["dataset"] == "ABS/RES_DWELL"
    catalogue.search("unemployment", provider="ABS")
    assert len(asked) == 1, "the list is read once"


def test_a_datasets_series_are_shown_in_words_with_their_latest_period_and_a_valid_call(asked):
    got = catalogue.search("Sydney median house price", "ABS/RES_DWELL")
    first = got["series"][0]
    assert first["series"] == "3.1GSYD.Q" and "Greater Sydney" in first["name"]
    assert (first["latest_period"], first["latest_value"]) == ("2026-Q3", "1400")
    assert got["series"][-1]["latest_period"] == "2014-Q1", "a series that stopped years ago goes last"
    call = first["download"]["args"]
    assert sources.build_url(call["source"], call["params"]).startswith(
        "https://data.api.abs.gov.au/rest/data/ABS,RES_DWELL,1.0.0/3.1GSYD.Q")


def test_an_unknown_provider_is_refused_and_an_unlisted_abs_code_falls_back_to_the_mirror(asked, monkeypatch):
    with pytest.raises(ValueError, match="ABS"):
        catalogue.search("house prices", provider="CoreLogic")
    monkeypatch.setattr(catalogue, "_get", lambda url: {"series": {"docs": [{"series_code": "A.B"}]}})
    assert catalogue.search("house prices", "ABS/OLDCODE")["series"][0]["series"] == "A.B"


def test_a_downloaded_file_is_named_after_its_series():
    from prophet_agent.opendata.store import _file_stem
    assert _file_stem("fred", {"id": "CPIAUCSL", "cosd": "2015-01-01"}) == "fred_CPIAUCSL"
    assert _file_stem("abs_sdmx", {"flow": "ABS,RES_DWELL,1.0.0", "key": "3.1GSYD.Q"}) == "abs_sdmx_ABS-RES-DWELL-1-0-0-3-1GSYD-Q"
    assert _file_stem("spy_holdings", {}) == "spy_holdings"
