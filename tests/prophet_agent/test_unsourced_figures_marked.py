"""A figure a sub-agent stated without a source is marked where it stands in the text the lead reads (EVSHARE, 2026-12-23)."""
from prophet_agent.runtime import goal as g

LANE = {"kind": "subagent", "agent_id": "a18", "lane": True, "status": "partial", "unverified": ["44.5%", "4,200", "0.42"],
        "answer": "Implied share **44.5%**; gap +$4,200, not $14,200. r = 0.42 (0.421 elsewhere). Latest share 25.7%, or 144.5%."}
SEEN = ("Implied share **44.5% [no source]**; gap +$4,200 [no source], not $14,200. r = 0.42 [no source] (0.421 elsewhere). "
        "Latest share 25.7%, or 144.5%.")


def test_the_lead_sees_the_mark_beside_the_figure_and_the_stored_report_is_unchanged():
    before = LANE["answer"]
    assert g._view(LANE)["answer"] == SEEN and LANE["answer"] == before


def test_a_paged_report_carries_the_same_marks():
    page = g._observation_tool([LANE]).fn({"step": 1}, "k")["text"]
    assert "44.5% [no source]" in page and "25.7% [no source]" not in page


def test_a_report_with_every_figure_sourced_reads_as_written():
    clean = {k: v for k, v in LANE.items() if k != "unverified"}
    assert g._view(clean)["answer"] == LANE["answer"]
    assert g._marked("in 2027 [no source]", ["2027"]) == "in 2027 [no source]"
