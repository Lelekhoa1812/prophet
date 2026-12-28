"""Remaining lookup and sandbox notes name the fact. They do not order the next call."""
from __future__ import annotations

import prophet_agent.tools.research_tools as rt
from prophet_agent.runtime.lanes import lane_brief
from prophet_agent.tools.opendata_tools import DOWNLOAD_WEB_DATA_SPEC


def test_an_uncached_page_note_names_the_gap_without_ordering_the_next_call(monkeypatch):
    monkeypatch.setattr(rt, "fetch_page", lambda *a, **k: (_ for _ in ()).throw(AssertionError("fetched")))
    out = rt.find_in_page_tool({"url": "https://stats.example.org/never-read", "queries": ["x"]}, "k")
    note = out["note"].lower()
    assert out["ok"] is False and out["in_cache"] is False
    assert "research cache" in note
    assert "web_fetch" in note
    assert "first" not in note
    assert "then" not in note


def test_the_download_spec_names_a_page_with_no_table_without_ordering_the_next_call():
    text = DOWNLOAD_WEB_DATA_SPEC["description"].lower()
    assert "no data table" in text
    assert "web_fetch" in text
    assert "extract_page_tables" in text
    assert "then extract_page_tables" not in text


def test_a_lane_brief_names_the_board_without_ordering_a_claim_before_search():
    text = lane_brief("a1").lower()
    assert "board" in text
    assert "before a search angle" not in text
