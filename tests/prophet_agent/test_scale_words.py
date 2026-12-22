"""An amount is the same amount however its scale is written. "$278 million" was refused when the source printed "$278M"
(TRANSIT, 2026-12-23), so right figures were taken out of answers."""
import pytest

from prophet_agent.runtime import grounding as gr


def _bad(source, answer):
    return gr.unverified(answer, [{"kind": "tool", "tool": "web_fetch", "result": {"text": source}}], "")


@pytest.mark.parametrize("source,answer", [
    ("fare relief of $278M", "It gave $278 million."), ("fare relief of $278 million", "It gave $278M."),
    ("cost $10,500.9 million", "It cost $10.5 billion."), ("cost $10,500.9 million", "It cost $10.5B."),
    ("27.9k jobs", "It has 27.9 thousand jobs."), ("3,311,487 thousand", "It cost $3.31 billion."),
    ("3.3 million people", "It has 3,300,000 people.")])
def test_the_same_amount_written_another_way_is_held(source, answer):
    assert _bad(source, answer) == []


@pytest.mark.parametrize("source,answer", [
    ("cost $10,500.9 million", "It cost $10.6 billion."), ("fare relief of $278M", "It gave $279 million."),
    ("3.3 million people", "It has 3,400,000 people.")])
def test_a_different_amount_is_still_refused(source, answer):
    assert _bad(source, answer)
