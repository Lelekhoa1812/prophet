"""A figure with research cited beside it must be in that research.

NURSES (2026-12-23): "35-40% of nurses report ... [our research on Staff survey]" came from the lead's memory; that research had found
nothing. In a mission holding thousands of numbers, any 35 or 40 matches something, so the search over all evidence passed it."""
from prophet_agent.runtime import grounding as gr

EMPTY = {"kind": "subagent", "agent_id": "a7", "name": "Staff survey", "status": "partial", "answer": "No survey results could be read.",
         "evidence": [{"kind": "tool", "tool": "web_search", "result": {"results": []}}]}
PLAN = {"kind": "subagent", "agent_id": "a9", "name": "Workforce plan", "status": "met", "answer": "It needs 170,000 to 190,000 nurses.",
        "evidence": [{"kind": "tool", "tool": "web_fetch", "result": {"text": "170,000-190,000 nurses by 2036"}}]}
NOISE = {"kind": "subagent", "agent_id": "a3", "name": "Beds", "status": "met", "answer": "x",
         "evidence": [{"kind": "tool", "tool": "web_fetch", "result": {"text": "35 wards, 40 beds, 85% full"}}]}
HISTORY = [EMPTY, PLAN, NOISE]


def test_a_remembered_figure_given_a_source_that_lacks_it_is_found():
    text = 'Pay fell. Staff surveys show 35-40% cannot cope [our research on "Staff survey" > headline indicators].'
    assert not gr.unverified(text, HISTORY, ""), "the search over all evidence cannot see it"
    assert {b.rstrip("%") for b in gr.miscited(text, HISTORY, "")} == {"35", "40"}


def test_a_figure_its_source_holds_passes_by_name_and_by_id():
    assert gr.miscited('It needs 170,000 to 190,000 nurses [our research on "Workforce plan"].', HISTORY, "") == []
    assert gr.miscited("It needs 170,000 to 190,000 nurses (a9).", HISTORY, "") == []


def test_only_the_sentence_with_the_citation_is_held_to_it():
    assert gr.miscited('Wards are 85% full. Staff are tired [our research on "Staff survey"].', HISTORY, "") == []


def test_a_judgement_the_cited_report_states_as_its_own_is_not_a_false_source():
    judged = {**EMPTY, "answer": "Judgement range 0.15 to 0.35.", "unverified": ["0.15", "0.35"]}
    assert gr.miscited("Elasticity is 0.15 to 0.35, a judgement (a7).", [judged], "") == []


def test_what_the_lead_computed_is_held_to_the_agent_it_cites():
    own = {"kind": "tool", "tool": "sandbox_python", "args": {}, "result": {"stdout": "gap per year 12,345"}}
    assert gr.miscited("That is 12,345 a year (a9).", [*HISTORY, own], "") == ["12,345"], "a9's report does not hold it"
    assert gr.miscited("That is 12,345 a year.", [*HISTORY, own], "") == [], "uncited, it is the lead's own computation"


def test_a_numbered_source_list_is_not_a_figure():
    assert gr.miscited("[13] `a7`: no survey results were found", HISTORY, "") == []
