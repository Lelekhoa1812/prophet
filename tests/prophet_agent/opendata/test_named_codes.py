"""The names a statistics office gives its codes travel with the download (mission HOUSING, 2026-12-22: ABS series 4, attached
dwellings, was reported to the person as detached houses)."""
from __future__ import annotations

import csv
import io

import pytest

from prophet_agent.datasets import DatasetStore
from prophet_agent.opendata import fetch, store
from prophet_agent.tools.opendata_tools import _result

HEAD = ("STRUCTURE,STRUCTURE_ID,STRUCTURE_NAME,ACTION,MEASURE,Measure,REGION,Region,TIME_PERIOD,Time Period,OBS_VALUE,"
        "Observation Value,OBS_COMMENT,Observation Comment\n")
ROW = 'DATAFLOW,ABS:RES_DWELL(1.0.0),"Dwellings: Medians, by Type",I,{m},{name},1GSYD,Greater Sydney,{t},,{v},,,\n'
UNITS = "Median Price of Attached Dwelling Transfers"
NAMED = HEAD + ROW.format(m=4, name=UNITS, t="2026-Q2", v=850) + ROW.format(m=4, name=UNITS, t="2026-Q3", v=825)
PLAIN = ("DATAFLOW,MEASURE,REGION,TIME_PERIOD,OBS_VALUE,OBS_COMMENT\nABS:RES_DWELL(1.0.0),4,1GSYD,2026-Q2,850,\n"
         "ABS:RES_DWELL(1.0.0),4,1GSYD,2026-Q3,825,\n")
PARAMS = {"flow": "ABS,RES_DWELL,1.0.0", "key": "4.1GSYD.Q"}


def _serve(monkeypatch, named):
    asked = []

    def download(url, **_):
        asked.append(url)
        body = named if "withlabels" in url else PLAIN
        if isinstance(body, Exception):
            raise body
        return {"bytes": body.encode(), "retrieved_at": "2026-12-22T00:00:00Z", "final_url": url, "content_type": "text/csv"}
    monkeypatch.setattr(fetch, "download", download)
    return asked


def _rows(datasets, meta):
    return list(csv.DictReader(io.StringIO(datasets.path(meta["id"]).read_text())))


def test_a_download_says_what_its_codes_stand_for(monkeypatch, tmp_path):
    _serve(monkeypatch, NAMED)
    datasets = DatasetStore(tmp_path)
    meta = store.download_to_dataset("abs_sdmx", PARAMS, datasets)
    rows = _rows(datasets, meta)
    assert rows[1]["MEASURE"] == "4" and rows[1]["MEASURE_NAME"] == UNITS
    # The plain format's columns and values are all there under their own names, and an empty label adds no column.
    assert [{k: v for k, v in r.items() if not k.endswith("_NAME")} for r in rows] == list(csv.DictReader(io.StringIO(PLAIN)))
    assert "TIME_PERIOD_NAME" not in rows[0] and "OBS_VALUE_NAME" not in rows[0]
    assert _result(meta, "abs.csv", {})["codes_mean"] == {"DATAFLOW": "Dwellings: Medians, by Type", "REGION": "Greater Sydney",
                                                          "MEASURE": UNITS}


def test_a_name_that_changes_from_row_to_row_is_not_given_as_the_name_of_all(monkeypatch, tmp_path):
    _serve(monkeypatch, NAMED + ROW.format(m=3, name="Median Price of Established House Transfers", t="2026-Q3", v=1400))
    told = _result(store.download_to_dataset("abs_sdmx", PARAMS, DatasetStore(tmp_path)), "abs.csv", {})
    assert "MEASURE" not in told["codes_mean"] and told["row_count"] == 3


@pytest.mark.parametrize("named", [fetch.DownloadError("the response is larger than 26214400 bytes"), PLAIN])
def test_the_plain_table_still_serves_when_the_names_cannot_be_had(monkeypatch, tmp_path, named):
    asked = _serve(monkeypatch, named)
    datasets = DatasetStore(tmp_path)
    meta = store.download_to_dataset("abs_sdmx", PARAMS, datasets)
    assert len(asked) == 2 and _rows(datasets, meta)[1]["OBS_VALUE"] == "825" and "codes_mean" not in _result(meta, "abs.csv", {})
