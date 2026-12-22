"""Inputs whose meaning is clear are used, not sent back to be reworded (comparison run, 2026-12-22)."""
from __future__ import annotations

import hashlib
import json

import pandas as pd
import pytest

from prophet_agent.tools import series_io
from prophet_agent.runtime.runner import Tool
from prophet_agent.tools.arguments import forgiving, settle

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
    assert settle({"query": "cpi"}, {"queries"}) == {"queries": ["cpi"]}
    assert settle({"recipient": "lead"}, {"to"}) == {"to": "lead"}
    assert settle({"question": "cpi"}, {"query"}) == {"query": "cpi"}
    assert settle({"question": "cpi"}, {"queries"}) == {"queries": ["cpi"]}
    assert settle({"symbols": ["GC=F"]}, {"symbol"}) == {"symbol": "GC=F"}
    assert settle({"symbols": ["GC=F", "SI=F"]}, {"symbol"}) == {"symbols": ["GC=F", "SI=F"]}    # which one is not ours to pick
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


def test_a_lookup_runs_without_an_argument_it_does_not_have_and_says_so():
    seen = []
    tool = forgiving(Tool("download_market_prices", lambda a, k: seen.append(a) or {"file": "x.csv"}), {"symbol", "start"})
    out = tool.fn({"symbol": "SPY", "start": "2026-01-01", "interval": "1wk"}, "k")
    assert seen == [{"symbol": "SPY", "start": "2026-01-01"}] and out["file"] == "x.csv"
    assert "interval" in out["ignored_arguments"] and "had no effect" in out["ignored_arguments"]
    assert "ignored_arguments" not in tool.fn({"symbol": "SPY"}, "k")


def test_only_lookups_are_forgiving():
    """A modelling tool keeps its refusal: an ignored argument there would change what the figure means."""
    from prophet_agent import tools
    offered = tools.default_tools()
    with pytest.raises(ValueError, match="unknown arguments"):
        offered["timesfm_forecast"].fn({"values": [1.0] * 40, "horizon": 3, "combine": "median"}, "k")
    assert not {"backtest_series", "scenario_forecast", "control_lab", "sandbox_python", "simulate_season"} & tools.LOOKUPS


def test_loading_tools_loads_the_known_ones_and_names_the_rest():
    from prophet_agent.runtime.capabilities import load_tools_tool
    offered = {n: Tool(n, lambda a, k: {}, doc=f"{n}()", title=n) for n in ("web_fetch", "board")}
    load = load_tools_tool(offered).fn
    got = load({"names": ["web_fetch", "save_series"]}, "k")
    assert [t["name"] for t in got["tools"]] == ["web_fetch"] and "save_series" in got["not_loaded"]
    with pytest.raises(ValueError, match="unknown tool save_series"):
        load({"names": ["save_series"]}, "k")


@pytest.mark.parametrize("name, kept", [("BTC-USD_daily.csv", True), ("BTCUSD.csv", True), ("btc.csv", True), ("ETH_daily.csv", False)])
def test_a_price_file_is_named_for_the_symbol_that_was_downloaded(tmp_path, monkeypatch, name, kept):
    from prophet_agent.datasets import DatasetStore
    from prophet_agent.tools import opendata_tools as od
    monkeypatch.setattr(od.market, "fetch_daily_prices", lambda s, a, b: {
        "ok": True, "csv": b"date,close\n2026-01-01,1.0\n2026-01-02,2.0\n", "endpoint": "https://x.test/BTC-USD", "source": "yahoo",
        "retrieved_at": 1.0, "returned_symbol": s, "entity_check": "ok", "currency": "USD", "exchange": "CCC", "failed": [],
        "row_count": 2, "first_date": a, "last_date": b})
    tool = od.download_market_prices_tool(od.OpenDataContext(DatasetStore(tmp_path), None), od.LiveMounts(None))
    out = tool.fn({"symbol": "BTC-USD", "start": "2026-01-01", "end": "2026-01-02", "name": name}, "k")
    assert ("name_note" in out) is not kept
    assert "ETH" not in str({k: v for k, v in out.items() if k != "name_note"})


def test_a_wrong_abs_request_names_the_exact_next_call():
    from prophet_agent.opendata import sources
    from prophet_agent.tools.opendata_tools import _next_after_failure
    said = _next_after_failure("abs_sdmx", {"flow": "ABS,ERP_COMP_SA_ASGS2021,1.0.0", "key": "9.GCCSA"})
    assert "dataset 'ABS/ERP_COMP_SA_ASGS2021'" in said
    assert "dataset 'ABS/LF'" in _next_after_failure("abs_sdmx", {"flow": "LF"})
    with pytest.raises(ValueError, match="dataset 'ABS/LF' lists its series"):
        sources.get("ABS/LF")


def test_every_accepted_forecast_argument_is_described():
    """The planner learns a tool from its description: `tilt` was accepted but never described (2026-12-22)."""
    from prophet_agent.tools.report_tool import ALLOWED_ARGS, FORECAST_REPORT_SPEC
    assert ALLOWED_ARGS <= set(FORECAST_REPORT_SPEC["args"])


def test_a_researcher_has_the_tools_its_downloads_point_it_to():
    """download_web_data sends a page without a data file to extract_page_tables, which a researcher did not have."""
    from prophet_agent.runtime import agents
    assert {"extract_page_tables", "extract_text_figures"} <= set(agents.get("researcher").tools)


def test_queries_given_as_objects_are_read_as_their_text():
    """Mission BTC (2026-12-22): web_research was refused for [{"query": "...", "recency": "month"}]."""
    given = {"queries": [{"query": "Tether reserves", "recency": "month"}, "Circle reserves", {"text": "no query here"}]}
    assert settle(given, {"queries"}) == {"queries": ["Tether reserves", "Circle reserves", {"text": "no query here"}]}


def test_a_backtest_pointed_at_the_downloaded_table_is_told_to_save_a_series(run_dir):
    (run_dir / "in" / "dwellings.csv").write_text("TIME_PERIOD,OBS_VALUE\n2026-Q1,5\n")
    with pytest.raises(ValueError, match="is a table run .* read, not a series it wrote.*pl.save_series"):
        series_io.source_path({"source": {"run_id": RUN, "file": "in/dwellings.csv"}})
    with pytest.raises(ValueError, match="that run wrote no files"):
        series_io.source_path({"source": {"run_id": RUN, "file": "in/never_there.csv"}})


def test_a_refused_market_symbol_says_where_an_economic_series_comes_from():
    from prophet_agent.opendata.sources import SOURCES
    from prophet_agent.tools.opendata_tools import _market_refusal
    text = _market_refusal("DFII10", [])
    assert "source fred and its code as id" in text and "^VIX" in text
    assert "id" in SOURCES["fred"].params


def test_a_hint_answers_the_error_that_stopped_the_cell():
    """Mission BTC (2026-12-22): pandas reports a missing key on a dated series through its date parser, and the hint spoke of dates."""
    from prophet_agent.tools.sandbox_tool import DATE_HINT, SERIES_SHAPE_HINT, _error_hint
    chain = ("Traceback (most recent call last):\n  File x, in _parse_with_reso\nValueError: Unknown datetime string format, unable to "
             "parse: values\n\nThe above exception was the direct cause of the following exception:\n\n"
             "Traceback (most recent call last):\n  File program.py, line 37\nKeyError: 'values'\n")
    assert _error_hint({"stderr": chain, "stdout": ""}) == SERIES_SHAPE_HINT
    assert _error_hint({"stderr": chain.replace("KeyError: 'values'", "KeyError: 'close'"), "stdout": ""}) is None
    dates = "Traceback (most recent call last):\n  File program.py\nValueError: unconverted data remains when parsing: ' 20:00'\n"
    assert _error_hint({"stderr": dates, "stdout": ""}) == DATE_HINT


def test_periods_saved_by_hand_date_the_series(run_dir):
    """Mission HOUSING (2026-12-22): 61 quarters saved under "periods" were ignored, so the age of the data was never checked."""
    args = _series(run_dir, {"name": "NSW", "values": [1.0, 2.0, 3.0], "periods": ["2025-Q4", "2026-Q1", "2026-Q2"], "notes": ["a", "b", "c"]})
    assert series_io.run_dates(args, "NSW") == ["2025-10-01", "2026-01-01", "2026-04-01"]
    args = _series(run_dir, {"series": [1.0, 2.0], "dates": ["2026Q1", "2026Q2"]})
    assert series_io.run_dates(args, "series") == ["2026-01-01", "2026-04-01"]
    args = _series(run_dir, {"values": [1.0, 2.0], "month": ["2026-05", "2026-06"]})
    assert series_io.run_dates(args, "series") == ["2026-05-01", "2026-06-01"]
    two = _series(run_dir, {"values": [1.0, 2.0], "start": ["2026-05", "2026-06"], "end": ["2026-06", "2026-07"]})
    assert series_io.run_dates(two, "series") is None, "which of two lists dates the series is not ours to pick"
    plain = _series(run_dir, {"series": [1.0, 2.0], "dates": ["2026-03-31", "2026-06-30 12:00"]})
    assert series_io.run_dates(plain, "series") == ["2026-03-31", "2026-06-30 12:00"]
