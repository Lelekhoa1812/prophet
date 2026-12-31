"""A search passage's relevance score and offsets are not figures the run read.

Corpus review of 31 December 2026 (round 20261215-202831 GOLD): the answer gave the Fed funds rate as 4.33%, no source said
so, and the figure check accepted it because a passage's relevance score was 4.3336."""
from prophet_agent.runtime import grounding

PASSAGE = {"text": "Households expect high inflation to be the norm.", "score": 4.3336, "start": 1293, "end": 1711,
           "reason": "query", "span": "5cc575002802:1293-1711"}
TEXT = "The Fed funds rate is 4.33% and stocks rose 1,293 points to 1,711."


def _run(result) -> list:
    return [{"kind": "tool", "tool": "web_research", "args": {}, "result": result}]


def test_a_score_and_offsets_support_no_figure():
    bad = grounding.unverified(TEXT, _run({"sources": [{"passages": [PASSAGE]}]}), "gold", None)
    assert "4.33%" in bad and "1,293" in bad and "1,711" in bad


def test_the_same_holds_for_the_full_result_and_a_sub_agent():
    wrapped = {"kind": "tool", "tool": "web_research", "args": {}, "result": {}, "full": {"passages": [PASSAGE]}}
    agent = {"kind": "subagent", "agent_id": "a1", "answer": "x", "evidence": _run({"passages": [PASSAGE]})}
    for history in ([wrapped], [agent]):
        assert "4.33%" in grounding.unverified(TEXT, history, "gold", None)


def test_figures_in_the_passage_text_still_count():
    passage = {**PASSAGE, "text": "The funds rate was 4.33% at 1,293 after 1,711 sessions."}
    assert grounding.unverified(TEXT, _run({"passages": [passage]}), "gold", None) == []


def test_a_score_a_tool_measured_still_counts():
    # A model score or a match score is a result, not retrieval metadata: the dict holds no passage text.
    assert grounding.unverified("The Brier score was 0.2153.", _run({"models": {"dc": {"score": 0.2153}}}), "epl", None) == []


def test_a_measured_score_beside_some_text_is_still_evidence():
    """Only a search passage (text with its offsets or span id) loses its score; a tool's own score keeps it."""
    history = [{"kind": "tool", "tool": "backtest", "args": {}, "result": {"text": "Dixon-Coles", "score": 0.2153}}]
    assert grounding.unverified("The Dixon-Coles RPS was 0.2153.", history, "", None) == []


def test_a_percent_written_with_a_narrow_space_is_still_a_percent():
    """Models write "13.7\u202f%". Read as a bare 13.7 it matched nothing, and only a search score had been hiding that."""
    history = [{"kind": "tool", "tool": "backtest", "args": {}, "result": {"weights": {"mean_reversion": 0.1372}}}]
    for space in ("\u202f", "\u2009", "\u00a0", " "):
        assert grounding.unverified(f"mean_reversion weighs 13.7{space}%.", history, "", None) == [], repr(space)
