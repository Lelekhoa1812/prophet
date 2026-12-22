"""Inputs whose meaning is clear are used, not sent back to be reworded (comparison run, 2026-12-22)."""
from __future__ import annotations

import hashlib
import json

import pandas as pd
import pytest

from prophet_agent.tools import series_io
from prophet_agent.tools.arguments import settle

RUN = "a" * 32
ENDPOINT = "https://query1.finance.yahoo.com/v8/finance/chart/GC%3DF?interval=1d"


@pytest.fixture()
def run_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path / "sandbox")
    monkeypatch.setattr(series_io, "DATASETS_ROOT", tmp_path / "datasets")
    for folder in ("in", "out"):
        (tmp_path / "sandbox" / RUN / folder).mkdir(parents=True)
    return tmp_path / "sandbox" / RUN


def _dataset(root, name, body, provenance):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({"sha256": hashlib.sha256(body).hexdigest(), "provenance": provenance}))


def _series(run_dir, doc):
    (run_dir / "out" / "series.json").write_text(json.dumps(doc))
    return {"source": {"run_id": RUN, "file": "out/series.json"}}


def test_a_price_series_is_traced_to_its_market_download(run_dir, tmp_path):
    body = b"date,close\n2026-01-01,1\n"
    (run_dir / "in" / "gold_daily.csv").write_bytes(body)
    _dataset(tmp_path / "datasets", "d1", body, {"source": "market", "endpoint": ENDPOINT})
    args = _series(run_dir, {"series": [1.0, 2.0, 3.0], "provenance": {"source": "Yahoo Finance GC=F", "unit": "USD/oz"}})
    prov = series_io.series_provenance(args)
    assert prov["origin"] == "retrieved" and prov["source_name"] == "Yahoo Finance GC=F" and prov["sources"][0]["url"] == ENDPOINT
    assert series_io.resolve_series(args)[0][1].tolist() == [1.0, 2.0, 3.0]


@pytest.mark.parametrize("origin", ["synthetic", "user"])
def test_a_series_is_not_given_a_source_it_did_not_claim(run_dir, tmp_path, origin):
    body = b"x"
    (run_dir / "in" / "a.csv").write_bytes(body)
    _dataset(tmp_path / "datasets", "d1", body, {"endpoint": ENDPOINT})
    args = _series(run_dir, {"series": [1.0], "provenance": {"origin": origin}})
    assert series_io.series_provenance(args) == {"origin": origin}


def test_a_source_nothing_downloaded_is_still_refused(run_dir):
    (run_dir / "in" / "typed.csv").write_bytes(b"typed by hand")
    args = _series(run_dir, {"series": [1.0], "provenance": {"source": "World Bank"}})
    with pytest.raises(ValueError, match="needs origin"):
        series_io.resolve_series(args)


def test_a_download_is_found_in_a_large_store(run_dir, tmp_path):
    root = tmp_path / "datasets"
    body = b"the one"
    (run_dir / "in" / "a.csv").write_bytes(body)
    for k in range(2100):
        _dataset(root, f"d{k:05d}", str(k).encode(), {"url": f"https://example.org/{k}"})
    _dataset(root, "wanted", body, {"url": "https://example.org/wanted"})
    assert series_io.input_source_urls(RUN) == {"a.csv": "https://example.org/wanted"}
    assert series_io._stored_download("https://example.org/0"), "the oldest record is found too"


def test_a_series_saved_by_hand_under_values_is_read(run_dir):
    args = _series(run_dir, {"name": "Sydney median", "values": [1.0, 2.0], "dates": ["2026-03-31", "2026-06-30"]})
    (name, values), = series_io.resolve_series(args)
    assert name == "Sydney median" and values.tolist() == [1.0, 2.0]
    with pytest.raises(ValueError, match="pl.save_series"):
        series_io.resolve_series(_series(run_dir, {"rows": 3}))


def test_a_name_another_tool_uses_for_the_same_argument_is_understood():
    assert settle({"query": "cpi", "max_results": 5}, {"query", "limit"}) == {"query": "cpi", "limit": 5}
    assert settle({"q": "cpi"}, {"query", "limit"}) == {"query": "cpi"}
    assert settle({"queries": ["cpi"]}, {"query"}) == {"query": "cpi"}
    assert settle({"limit": 3, "max_results": 5}, {"limit"}) == {"limit": 3, "max_results": 5}, "two values: the tool refuses"
    assert settle({"colour": 1}, {"limit"}) == {"colour": 1}


def test_a_file_with_a_date_far_outside_the_usual_range_is_profiled(tmp_path):
    from prophet_agent.sandbox import prophet_lib as pl
    out = {"columns": [{"name": "v"}], "issues": []}
    dates = pd.Series(list(pd.date_range("2020-01-01", periods=40).astype("datetime64[s]")) + [pd.Timestamp("9999-12-31").as_unit("s")])
    values = pd.Series([1.0, 1.1] * 20 + [500.0])
    pl._outlier_facts(out, {"v": values}, dates.astype("datetime64[s]"))
    pl._outlier_facts(out, {"v": values}, dates.astype("datetime64[s]").dt.tz_localize("UTC"))
    assert out['columns'][0]['name'] == 'v'
