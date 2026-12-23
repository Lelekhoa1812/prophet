"""A live inflation run (2026-12-23) sent `source` with the latest number in `values` and was refused four times running.

One number can never be a series, so the file named by `source` is what was meant. A real list beside a source is still refused.
"""
from __future__ import annotations

import json

import pytest

from prophet_agent.tools import series_io

RUN = "0" * 32


@pytest.fixture
def stored(tmp_path, monkeypatch):
    monkeypatch.setattr("prophet_agent.sandbox.runner.SANDBOX_ROOT", tmp_path)
    monkeypatch.setattr(series_io, "_out_file", lambda run, rel: tmp_path / "series.json")
    (tmp_path / "series.json").write_text(json.dumps({"series": [1.0, 2.0, 3.0], "provenance": {"origin": "synthetic"}}))
    return {"run_id": RUN, "file": "out/series.json"}


@pytest.mark.parametrize("stray", [[], [3.9]])
def test_a_stray_value_beside_a_source_reads_the_source(stored, stray):
    (name, values), = series_io.resolve_series({"source": stored, "values": stray})
    assert list(values) == [1.0, 2.0, 3.0]


def test_two_real_inputs_are_refused_and_the_refusal_says_what_to_drop(stored):
    with pytest.raises(ValueError, match="give exactly one of values or source.*leave values out"):
        series_io.resolve_series({"source": stored, "values": [1.0, 2.0]})
