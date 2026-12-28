"""A refused finish or a failed fact check names the gap. It does not order the next tool call."""
from pathlib import Path

from prophet_agent.runtime import goal

GOAL = Path(__file__).resolve().parents[2] / "src" / "prophet_agent" / "runtime" / "goal.py"


def test_a_refused_finish_names_the_gap_without_ordering_a_tool_call():
    text = GOAL.read_text(encoding="utf-8")
    assert "Call a tool that closes this gap" not in text
    assert "Your last finish was refused" in text


def test_a_failed_fact_check_names_the_gap_without_ordering_a_tool_call():
    text = GOAL.read_text(encoding="utf-8")
    assert "Fix the cause with a tool call before finishing" not in text
    assert "A required check failed on the evidence" in text


def test_a_repeated_call_names_the_stored_result_without_ordering_read_observation():
    note = goal._repeat_obs("web_search", {"query": "x"},
                            [{"kind": "tool", "tool": "web_search", "args": {"query": "x"}, "result": {"ok": True}}],
                            1)["note"]
    assert "call read_observation" not in note
    assert "step 1" in note


def test_the_stall_notice_names_the_repeated_result_without_forbidding_the_next_move():
    text = GOAL.read_text(encoding="utf-8")
    assert "do not run this step again" not in text
    assert "That result already exists" in text
