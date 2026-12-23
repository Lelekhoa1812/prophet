"""An answer is not evidence for itself: the claim check does not read the lead's own drafts."""
from prophet_agent.runtime import goal


def test_the_leads_draft_is_left_out_of_the_passages_and_the_tool_results_stay():
    history = [
        {"kind": "tool", "tool": "web_research", "args": {}, "result": {"text": "Vacant dwellings: 15,912"}},
        {"kind": "finish", "conclusion": "Vacancy is 6.8%", "estimates": [{"basis": "vacancy 6.8%", "low": 1, "central": 2, "high": 3}]},
        {"kind": "evaluation", "verdict": "not_met", "reason": "the 6.8% vacancy needs a source"}]
    block = goal._evidence_block(goal._without_own_words(history), goal.Memo())
    assert "15,912" in block and "6.8" not in block
    assert "6.8" in goal._evidence_block(history, goal.Memo())
    assert len(goal._without_own_words(history)) == len(history)
