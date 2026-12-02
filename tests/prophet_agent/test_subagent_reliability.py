"""Round 20261203-093650: 41 sub-agents, 2 met. Their evaluators refused reports that named what no source would give; a researcher
called a tool it was never given nine times; a researcher downloaded a FRED file it could not read; and the health record
called 41 reports usable when 36 were the harness's scaffold."""
from __future__ import annotations

from prophet_agent.runtime import agents
from prophet_agent.runtime.goal import SUB_EVAL_NOTE, Memo, _eval_messages

SCAFFOLD = "PARTIAL REPORT: this sub-agent stopped before meeting its brief because its finish was judged short."


def _step(answer: str) -> dict:
    return {"output": {"kind": "subagent", "status": "partial", "reason": "The sub-agent finished short of its brief: x",
                       "answer": answer, "evidence": [{"kind": "tool", "tool": "web_research", "result": {"sources": [1]}}]}}


def test_a_sub_agents_evaluator_is_told_what_a_met_report_may_leave_out():
    lead = _eval_messages("goal", [], Memo(), "", False)[0]["content"]
    sub = _eval_messages("goal", [], Memo(), "", True)[0]["content"]
    assert SUB_EVAL_NOTE not in lead and sub.endswith(SUB_EVAL_NOTE)
    assert "bot check" in sub and "Judge met then" in sub


def test_the_researcher_can_read_a_file_it_downloads_and_has_room_to_work():
    researcher = agents.TYPES["researcher"]
    assert "inspect_data" in researcher.tools and researcher.steps >= 20


def test_the_health_record_counts_scaffolds_apart_from_written_reports():
    steps = [_step(SCAFFOLD), _step(SCAFFOLD), _step("Findings: the WGC says central banks bought 220 t in Q3.")]
    h = agents.health(steps)
    assert h["scaffold_reports"] == 2 and h["subagents"] == 3
