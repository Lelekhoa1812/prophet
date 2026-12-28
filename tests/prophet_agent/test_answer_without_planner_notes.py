"""The delivered answer is for the person. Planner working notes stay out of it.

Live GPR 4f08ce3b (2026-12-28): the written answer copied the planner's evidence dump and a clipped
read_observation marker. Those notes are for the planner, not the reader.
"""
from prophet_agent.runtime.goal import strip_planner_notes

LIVE = (
    "## Answer\n\n"
    "A sustained rise in geopolitical risk would likely increase Australia's terms of trade.\n\n"
    "## What supports it\n\n"
    "The transmission mechanism is mapped with driver_map, showing that geopolitical risk first raises "
    "commodity prices (iron ore, coal, LNG, gold), which improves t...[read_observation with step 40 pages the rest]\n\n"
    "Evidence so far (oldest first):\n"
    "42. {\"conclusion\":\"A sustained rise in geopolitical risk\",\"kind\":\"finish\"}\n"
    "43. {\"kind\":\"evaluation\",\"verdict\":\"not_met\"}\n"
)


def test_planner_evidence_dump_and_clip_marker_are_kept_out_of_the_answer():
    out = strip_planner_notes(LIVE)
    assert "Evidence so far (oldest first):" not in out
    assert "read_observation" not in out
    assert '{"kind":"evaluation"' not in out
    assert "terms of trade" in out
    assert "which improves t" not in out
    assert "What supports it" not in out
    assert out.rstrip().endswith((".", "!", "?"))


def test_an_answer_without_planner_notes_is_unchanged():
    text = "## Answer\n\nThe cash rate is 4.85 per cent.\n"
    assert strip_planner_notes(text) == text


def test_a_clip_with_no_complete_sentence_does_not_empty_the_answer():
    text = "which improves t...[read_observation with step 40 pages the rest]"
    out = strip_planner_notes(text)
    assert out
    assert "read_observation" not in out
