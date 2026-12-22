"""What a sub-agent reported stays readable after its step is folded into the memory.

Comparison run HOUSING (2026-12-22): eleven researchers reported, and the answer called itself "purely extrapolative". The lead,
the judge and the writer read one shared memory, and a folded report was one line of 240 characters in it.
"""
from __future__ import annotations

from prophet_agent.runtime import goal as g


def _report(n: int, text: str, **over) -> dict:
    return {"kind": "subagent", "agent_id": f"a{n}", "agent_type": "researcher", "lane": True, "task": f"topic {n}",
            "status": "partial", "answer": text, **over}


def _writer_sees(history: list[dict], covered: int) -> str:
    return g._compose_messages("Forecast house prices", history, g.Memo("memory", covered), "", "draft")[1]["content"]


def test_a_folded_report_reaches_the_writer_whole():
    text = "Listings rose. " * 100 + "The cash rate is the driver that matters most."
    assert "the driver that matters most" in _writer_sees([_report(1, text), {"kind": "tool", "tool": "x"}], 1)


def test_a_report_still_in_view_is_not_repeated():
    assert _writer_sees([_report(1, "Only once, please.")], 0).count("Only once, please.") == 1


def test_many_long_reports_share_the_space_and_say_how_to_read_the_rest():
    history = [_report(n, f"report {n} " + "word " * 2000) for n in range(1, 31)]
    seen = g._folded_reports(history, 30)
    assert all(f"report {n} " in seen for n in range(1, 31))
    assert "read_observation with step 30 pages the rest" in seen
    assert len(seen) < max(g.REPORTS_CHARS, 30 * g.REPORT_MIN_CHARS) + 30 * 300          # the shared space, plus a heading each


def test_a_short_report_leaves_its_space_to_a_long_one():
    history = [_report(1, "short"), _report(2, "y" * 15_000)]
    assert "y" * 15_000 in g._folded_reports(history, 2)


def test_a_replaced_report_is_left_out():
    history = [_report(1, "stale words", superseded_by="a2"), _report(2, "current words")]
    seen = g._folded_reports(history, 2)
    assert "stale words" not in seen and "current words" in seen
