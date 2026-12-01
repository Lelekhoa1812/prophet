"""agents.health classes how each sub-agent ended and counts its own search queries. Synthetic steps only."""
from __future__ import annotations

from prophet_agent.runtime.agents import health


def _sub(status, reason="", evidence=()):
    return {"name": "lane:x", "output": {"kind": "subagent", "status": status, "reason": reason, "evidence": list(evidence)}}


def test_health_classes_each_ending_and_counts_its_own_queries():
    own = {"kind": "tool", "tool": "web_research", "result": {"searched_queries": ["a", "b", "c"],
                                                               "search_diagnostics": ["a: every backend failed"],
                                                               "sources": [{"id": "S1"}]}}
    seeded = {**own, "seeded": True}
    repeat = {**own, "note": "this call was already made at step 2; ..."}
    empty = {"kind": "tool", "tool": "web_research", "result": {"searched_queries": ["d"], "search_diagnostics": ["d: x"]}}
    steps = [{**_sub("met", evidence=[seeded, own, repeat]), "output": {**_sub("met", evidence=[seeded, own, repeat])["output"],
                                                                       "answer": "S1 says so."}},
             _sub("partial", "The analysis kept repeating the same step (web_research at step 3)", [{"kind": "pivot"}, empty]),
             _sub("checkpoint", "budget"),
             _sub("not_met", "the sub-agent gave no written answer: x"),
             {"name": "plan:0", "output": {"action": "finish"}}]
    h = health(steps)
    assert (h["subagents"], h["met"], h["repeat_stop"], h["out_of_steps"], h["no_report"]) == (4, 1, 1, 1, 1)
    assert h["met_share"] == 0.25 and h["pivots"] == 1 and h["usable_reports"] == 1
    assert (h["research_calls"], h["queries"], h["queries_failed_everywhere"], h["research_calls_without_source"]) == (2, 4, 2, 1)


def test_health_of_a_mission_without_sub_agents():
    assert health([])["subagents"] == 0 and health([])["met_share"] is None
