"""Live missions of 2026-12-28 refused neighbouring argument names. The tools read those names; they still refuse a
call that names no evidence, and they still refuse a different model.
"""
from __future__ import annotations

import numpy as np
import pytest

from prophet_agent.forecast import timesfm as timesfm_mod
from prophet_agent.forecast.types import Forecast
from prophet_agent.tools.agent_messages_tool import agent_messages_tool
from prophet_agent.tools.fundamentals_tool import _driver_map
from prophet_agent.tools import report_tool as rt
from tests.prophet_agent.test_agent_messages_tool import call, setup


class _Engine:
    checkpoint = "stub"
    global_context = 32

    def forecast_batch(self, series_list, horizon):
        point = np.full((len(series_list), horizon), 100.0)
        quant = np.repeat(point[:, :, None], 9, axis=2)
        return Forecast(point, quant)


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(timesfm_mod.TimesFMEngine, "get", classmethod(lambda cls: _Engine()))


def test_forecast_report_accepts_the_pack_field_names_gold_sent(engine):
    out = rt._run({
        "values": list(range(40)), "horizon": 3, "title": "Gold",
        "chart": True, "docx": True, "forecast": "pack", "manifest": True, "notes": "n",
        "pdf": True, "subtitle": "USD", "unit": "oz", "xlsx": True,
    }, "k")
    assert len(out["forecast"]["point"]) == 3


def test_forecast_report_still_refuses_a_different_model_name(engine):
    with pytest.raises(ValueError, match="unknown arguments"):
        rt._run({"values": list(range(40)), "horizon": 3, "model": "other"}, "k")


def test_agent_messages_report_ignores_the_help_text_sent_as_report(tmp_path):
    store, mission, sessions = setup(tmp_path / "state.db")
    sessions.create(mission, "a5", agent_type="researcher", brief="task: find the close")
    parent = agent_messages_tool(sessions, mission, "main")
    got = call(parent, {"action": "report", "agent_id": "a5", "report": "what the agent handed over"})
    assert got["agent_id"] == "a5"
    store.close()


def test_driver_map_drops_as_of_and_regime_and_reads_basis_as_evidence():
    out = _driver_map({
        "as_of": "2026-12-28",
        "regime": "late-cycle / risk-off correction",
        "target": "S&P 500 index level",
        "drivers": [{
            "basis": "news reports of the 2026-12-09 FOMC decision (Seeking Alpha)",
            "confidence": "high for direction",
            "family": "monetary policy",
            "overlap": "inflation and real yields",
            "route": "Higher policy rate raises equity discount rate",
            "signal": "FOMC raised federal funds target range by 25 bp to 4.00%-4.25%",
            "size": "25 bp hike",
        }],
    }, "k")
    got = out["findings"][0]
    assert got["family"] == "monetary_policy"
    assert "FOMC" in got["evidence"] or "Seeking Alpha" in got["evidence"]
    assert got["kind"] == "researched"


def test_kind_copied_from_the_tool_help_is_read_as_researched():
    out = _driver_map({"action": "record", "findings": [{
        "family": "inflation", "signal": "CPI 3.1% y/y",
        "kind": "researched (read in a source)",
        "direction": "up", "effect": "Board tends to raise the cash rate",
        "evidence": "https://www.rba.gov.au/monetary-policy/about.html",
    }]}, "k")
    assert out["findings"][0]["kind"] == "researched"


def test_a_driver_with_no_source_is_still_refused():
    with pytest.raises(ValueError, match="evidence"):
        _driver_map({"drivers": [{"family": "monetary policy", "signal": "FOMC raised rates"}]}, "k")
