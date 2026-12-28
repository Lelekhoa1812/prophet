"""After several research rounds the lead is asked to write a draft. The note does not order that as the next step."""
from prophet_agent.runtime.goal import _rounds_note


def test_the_draft_due_note_does_not_order_the_next_step():
    due = _rounds_note(5, True)
    assert "the next step is the draft" not in due
    assert "Finish with" not in due
    assert "draft" in due.lower()
    assert "finish" in due.lower()
    assert "not from memory" in due
    early = _rounds_note(1, False)
    assert "the next step is the draft" not in early
