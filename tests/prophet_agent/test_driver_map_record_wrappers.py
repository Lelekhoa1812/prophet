"""driver_map reads findings, benchmarks and figures wrapped as {record: [...]}.

China steel c781690c (2026-12-29): three record calls failed because the lists arrived
inside a `record` object. The first two were refused as finding 1 with no family; the
third was refused because benchmarks was not a list. Unwrapping keeps the research.
A finding with no evidence is still refused.
"""
from __future__ import annotations

import pytest

from prophet_agent.tools.fundamentals_tool import _driver_map, stored_map_args

URL = "https://www.rba.gov.au/monetary-policy/about.html"


def _finding(**extra):
    row = {"family": "inflation", "signal": "CPI 3.1% y/y", "kind": "researched",
           "direction": "up", "effect": "Board tends to raise the cash rate",
           "evidence": URL}
    row.update(extra)
    return row


def _benchmark(**extra):
    row = {"source": "RBA", "value": "3.85-4.10", "what": "cash rate", "evidence": URL}
    row.update(extra)
    return row


def _figure(**extra):
    row = {"measure": "CPI", "value": "3.1", "as_of": "2026-09", "source": "ABS",
           "unit": "%", "definition": "trimmed mean"}
    row.update(extra)
    return row


def test_findings_benchmarks_and_figures_wrapped_as_record_are_kept():
    out = _driver_map({"action": "record",
                       "findings": {"record": [_finding()]},
                       "benchmarks": {"record": [_benchmark()]},
                       "figures": {"record": [_figure()]}}, "k")
    assert [f["family"] for f in out["findings"]] == ["inflation"]
    assert out["benchmarks"][0]["source"] == "RBA"
    assert out["figures"][0]["measure"] == "CPI"


def test_a_findings_wrapper_that_also_holds_benchmarks_and_figures_is_read():
    out = _driver_map({"action": "record",
                       "findings": {"record": [_finding()],
                                    "benchmarks": [_benchmark()],
                                    "figures": [_figure()]}}, "k")
    assert [f["family"] for f in out["findings"]] == ["inflation"]
    assert out["benchmarks"][0]["value"] == "3.85-4.10"
    assert out["figures"][0]["value"] == "3.1"


def test_benchmarks_wrapped_with_a_measure_are_kept():
    out = _driver_map({"action": "record", "findings": [_finding()],
                       "benchmarks": {"measure": "cash rate", "record": [_benchmark()]}}, "k")
    assert out["benchmarks"][0]["source"] == "RBA"


def test_a_wrapped_record_with_no_evidence_is_still_refused():
    with pytest.raises(ValueError, match="evidence"):
        _driver_map({"action": "record",
                     "findings": {"record": [{"family": "inflation", "signal": "CPI 3%",
                                              "kind": "researched", "direction": "up"}]}}, "k")


def test_kind_judgement_is_read_as_researched():
    out = _driver_map({"action": "record", "findings": [_finding(kind="judgement")]}, "k")
    assert out["findings"][0]["kind"] == "researched"
    assert out["findings"][0]["family"] == "inflation"


def test_stored_wrapped_args_read_back_as_lists():
    args = {"action": "record", "findings": {"record": [_finding()]},
            "benchmarks": {"measure": "cash rate", "record": [_benchmark()]}}
    got = stored_map_args(args)
    assert got is not None
    assert [f["family"] for f in got["findings"]] == ["inflation"]
    assert got["benchmarks"][0]["source"] == "RBA"
