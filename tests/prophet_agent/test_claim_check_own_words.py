"""An answer is not evidence for itself: the claim check does not read the lead's own drafts."""
from prophet_agent.runtime import claim_check, goal


def test_the_leads_draft_is_left_out_of_the_passages_and_the_tool_results_stay():
    history = [
        {"kind": "tool", "tool": "web_research", "args": {}, "result": {"text": "Vacant dwellings: 15,912"}},
        {"kind": "finish", "conclusion": "Vacancy is 6.8%", "estimates": [{"basis": "vacancy 6.8%", "low": 1, "central": 2, "high": 3}]},
        {"kind": "evaluation", "verdict": "not_met", "reason": "the 6.8% vacancy needs a source"}]
    block = goal._evidence_block(goal._without_own_words(history), goal.Memo())
    assert "15,912" in block and "6.8" not in block
    assert "6.8" in goal._evidence_block(history, goal.Memo())
    assert len(goal._without_own_words(history)) == len(history)


def test_a_percentage_the_evidence_holds_only_as_another_number_is_named_for_a_look():
    passages = "Over the next 12 months. Vacancy 6.82% in November. Mean change 3.1%."
    answer = "Investor loans rose ~12% in six months. Vacancy is 6.8%. A share of 40 per cent rents."
    found = claim_check.unseen_percentages(answer, passages)
    assert [f.split(":")[0] for f in found] == ["12%", "40 per cent"] and "Investor loans" in found[0]
    text = claim_check._messages("g", answer, passages)[1]["content"]
    assert "no passage prints as a percentage" in text and "- 12%" in text
    assert "no passage prints" not in claim_check._messages("g", "Vacancy is 6.8%.", passages)[1]["content"]


class _Says:
    def __init__(self, claims):
        self.claims = claims

    def decide(self, *_a, **_k):
        return {"calculations": [], "claims": self.claims, "readings": []}


def test_a_cited_percentage_nothing_gathered_shows_reaches_the_judge():
    quote = "ABS housing finance data shows investor loans rose ~12% after past cuts."
    said = {"quote": quote, "source_or_agent": "ABS 5601.0", "verdict": "cannot_tell", "why": "The passages do not say."}
    got = claim_check._check(_Says([said]), "g", quote, "a lag of 12 months")["findings"]
    assert len(got) == 1 and "12%" in got[0]["detail"] and "nothing the research gathered" in got[0]["detail"]
    # Silent on a claim whose percentage the evidence does print, or that has none: not a finding.
    assert claim_check._check(_Says([said]), "g", quote, "investor loans rose 12%")["findings"] == []
    assert claim_check._check(_Says([{**said, "source_or_agent": "none named"}]), "g", quote, "12 months")["findings"] == []
    vague = {**said, "quote": "Investor loans rose after past cuts."}
    assert claim_check._check(_Says([vague]), "g", quote, "a lag of 12 months")["findings"] == []
