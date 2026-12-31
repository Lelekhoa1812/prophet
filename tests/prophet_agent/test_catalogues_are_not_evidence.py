"""A number in a tool's own description is not a reading.

Motivation (second AUD/USD run, 2026-12-31): the answer gave household debt as about 180%, no source held that figure, and
the figure check accepted it against "-180 to 180" in the parameter list of the data-source catalogue.
"""
from __future__ import annotations

import pytest

from prophet_agent.runtime import grounding

SCHEMA = {"sources": [{"key": "weather", "params": {"longitude": {"description": "Longitude in degrees, -180 to 180."}}}]}
ANSWER = "Household debt is about 180% of disposable income."


@pytest.mark.parametrize("tool", ["open_data_sources", "load_tools"])
def test_a_catalogue_does_not_support_a_figure(tool):
    history = [{"kind": "tool", "tool": tool, "args": {}, "result": SCHEMA}]
    assert "180%" in grounding.unverified(ANSWER, history, "")
    assert "180%" in grounding.unverified(ANSWER, [{"kind": "subagent", "evidence": history}], "")


def test_a_reading_still_supports_it():
    history = [{"kind": "tool", "tool": "sandbox_python", "args": {"code": "print(x)"}, "result": {"stdout": "ratio 180"}}]
    assert grounding.unverified(ANSWER, history, "") == []
